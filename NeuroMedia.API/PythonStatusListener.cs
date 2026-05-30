using System.Net.WebSockets;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Channels;
using System.Threading.Tasks;
using System.Web.Mvc;

using Azure.Core;

using MediatR;

using Microsoft.AspNetCore.Components.Forms;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Kiota.Abstractions.Authentication;

using NeuroMedia.Application.Features.Videos.Commands.ChangeVideoAnlysisState;
using NeuroMedia.Application.Features.Videos.Commands.UpdateAnalysisResults;
using NeuroMedia.Application.Features.Videos.Commands.UpdateVideoAnlysisState;
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Features.Videos.Queries.GetAllVideosToAnalyze;
using NeuroMedia.Application.Features.Videos.Queries.GetVideoStreamByBlobPath;
using NeuroMedia.Application.Interfaces.Services;
using NeuroMedia.Application.Logging;
using NeuroMedia.Domain.Enums;

using Newtonsoft.Json.Linq;

namespace NeuroMedia.API
{
    public interface IPythonAnalysisDispatcher
    {
        Task EnqueueAnalyze(Stream content, string videoId, CancellationToken ct = default);
    }

    public class PythonStatusListener : BackgroundService, IPythonAnalysisDispatcher
    {
        private readonly Channel<(string videoId, Stream content)> _commands;
        private ClientWebSocket? _socket;
        private readonly IServiceScopeFactory _scopeFactory;
        private readonly ILogger<PythonStatusListener> _logger;


        public PythonStatusListener(IServiceScopeFactory scopeFactory, ILogger<PythonStatusListener> logger)
        {
            _scopeFactory = scopeFactory;
            _logger = logger;
            var options = new BoundedChannelOptions(20)
            {
                SingleReader = true,
                SingleWriter = false,
                FullMode = BoundedChannelFullMode.Wait
            };
            _commands = Channel.CreateBounded<(string, Stream)>(options);
        }

        public async Task EnqueueAnalyze(Stream content, string videoId, CancellationToken cancellationToken = default)
        {
            await _commands.Writer.WriteAsync((videoId, content), cancellationToken);
        }

        protected override async Task ExecuteAsync(CancellationToken stoppingToken)
        {
            while (!stoppingToken.IsCancellationRequested)
            {
                try
                {
                    _socket = new ClientWebSocket();
                    _logger.LogInformation("Connecting to Python WebSocket at ws://localhost:5001/ws/analyze");
                    await _socket.ConnectAsync(new Uri("ws://localhost:5001/ws/analyze"), stoppingToken); // TODO: hide url in config

                    var receiveTask = ReceiveMessage(_socket, stoppingToken);
                    var sendTask = SendMessage(_socket, stoppingToken);

                    var completed = await Task.WhenAny(receiveTask, sendTask);
                    try
                    {
                        await completed;
                    }
                    catch (OperationCanceledException) { }
                    catch (Exception ex)
                    {
                        _logger.LogWarning(ex, "WebSocket send/receive task faulted");
                    }

                    try
                    {
                        await _socket.CloseAsync(WebSocketCloseStatus.NormalClosure, "restart", stoppingToken);
                    }
                    catch (Exception ex)
                    {
                        _logger.LogWarning(ex, "Error while closing websocket");
                    }
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "WebSocket connection failed, retrying in 2s");
                    try
                    {
                        await Task.Delay(2000, stoppingToken);
                    }
                    catch (OperationCanceledException) { }
                }
            }
        }

        private async Task ReceiveMessage(ClientWebSocket socket, CancellationToken cancellationToken)
        {
            var buffer = new byte[8192];
            while (socket.State == WebSocketState.Open && !cancellationToken.IsCancellationRequested)
            {
                var result = await socket.ReceiveAsync(buffer, cancellationToken);
                if (result.MessageType == WebSocketMessageType.Close)
                {
                    break;
                }
                var raw = Encoding.UTF8.GetString(buffer, 0, result.Count);

                await OnReceiveMessage(raw);
            }
        }

        private static JsonDocument TryParseJsonMessage(string raw)
        {
            JsonDocument doc;
            try
            {
               doc = JsonDocument.Parse(raw);
                return doc;
            }
            catch (JsonException ex)
            {
                throw new InvalidOperationException("Failed to parse json message.", ex);
            }
        }
        private async Task OnReceiveMessage(string raw)
        {
            var doc = TryParseJsonMessage(raw);

            var root = doc.RootElement;
            if (!root.TryGetProperty("message", out var markerProperty))
            {
                return;
            }
            var marker = markerProperty.GetString();
            switch (marker)
            {
                case "analysisResult":
                    try
                    {
                        if (root.TryGetProperty("analysisText", out var text))
                        {
                            var analysisText = text.GetString();
                            if (root.TryGetProperty("videoId", out var id))
                            {
                                if (int.TryParse(id.GetString(), out var videoId))
                                {
                                    using var scope = _scopeFactory.CreateScope();
                                    var mediator = scope.ServiceProvider.GetRequiredService<IMediator>();
                                    await mediator.Send(new UpdateVideoAnalysisResultsCommand(videoId, analysisText, Roles.MedicalGroup, new LogRow().UpdateCallerProperties()));

                                    await mediator.Send(new UpdateVideoAnalysisStateCommand(videoId, AnalysisState.Analyzed, new LogRow().UpdateCallerProperties()));
                                }
                            }
                        }
                    }
                    catch (Exception ex)
                    {
                        throw new InvalidOperationException("Failed to update Analysis Results.", ex);
                    }
                    break;
                default:
                    _logger.LogInformation("The message is different from analysis results.");
                    break;
            }
        }
        private async Task SendMessage(ClientWebSocket socket, CancellationToken cancellationToken)
        {
            while (socket.State == WebSocketState.Open && !cancellationToken.IsCancellationRequested)
            {
                using var scope = _scopeFactory.CreateScope();
                var mediator = scope.ServiceProvider.GetRequiredService<IMediator>();

                var (videoId, content) = await _commands.Reader.ReadAsync(cancellationToken);

                var startPayload = JsonSerializer.Serialize(new { message = "start", videoId });
                var startBytes = Encoding.UTF8.GetBytes(startPayload);
                try
                {
                    await socket.SendAsync(startBytes, WebSocketMessageType.Text, true, cancellationToken);
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "Failed to send start for video {VideoId}", videoId);

                    content.Dispose();

                    continue;
                }

                var buffer = new byte[64 * 1024];
                try
                {
                    int read;
                    while ((read = await content.ReadAsync(buffer, 0, buffer.Length, cancellationToken)) > 0)
                    {
                        var segment = new ArraySegment<byte>(buffer, 0, read);
                        var sent = false;
                        var maxAttempts = 3;
                        for (var attempt = 1; attempt <= maxAttempts && !sent; attempt++)
                        {
                            try
                            {
                                await socket.SendAsync(segment, WebSocketMessageType.Binary, true, cancellationToken);
                                sent = true;
                            }
                            catch (OperationCanceledException)
                            {
                                throw;
                            }
                            catch (Exception ex)
                            {
                                _logger.LogWarning(ex, "Binary send attempt {Attempt} failed for video {VideoId}", attempt, videoId);
                                if (attempt < maxAttempts)
                                {
                                    try { await Task.Delay(TimeSpan.FromSeconds(Math.Pow(2, attempt)), cancellationToken); } catch (OperationCanceledException) { throw; }
                                }
                            }
                        }

                        if (!sent)
                        {
                            _logger.LogError("Failed to send binary chunk for video {VideoId}", videoId);
                            break;
                        }
                    }
                }
                finally
                {
                    try {
                        content.Dispose();
                    }
                    catch { }
                }

                var endPayload = JsonSerializer.Serialize(new { message = "end", videoId });
                var endBytes = Encoding.UTF8.GetBytes(endPayload);
                try
                {
                    await socket.SendAsync(endBytes, WebSocketMessageType.Text, true, cancellationToken);
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "Failed to send end for video {VideoId}", videoId);
                    continue;
                }

                if (!int.TryParse(videoId, out var videoIdInt))
                {
                    _logger.LogError("Invalid videoId provided for analysis: {VideoId}", videoId);
                    continue;
                }

                await mediator.Send(new UpdateVideoAnalysisStateCommand(videoIdInt, AnalysisState.IsAnalyzing, new LogRow().UpdateCallerProperties()), cancellationToken);
            }
        }
    }
}
