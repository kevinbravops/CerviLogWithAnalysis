using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;

using Microsoft.AspNetCore.SignalR;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Extensions.Hosting;

using NeuroMedia.API;
using NeuroMedia.Application.Features.Videos.Commands.UploadVideoFile;
using NeuroMedia.Application.Services;

namespace NeuroMedia.Infrastructure.Services
{
    public class VideoAnalysisWorker : BackgroundService
    {
        private readonly IBackgroundJobQueue _queue;
        private readonly IPythonAnalysisDispatcher _dispatcher;
        private readonly ILogger<VideoAnalysisWorker> _logger;


        public VideoAnalysisWorker(
            IBackgroundJobQueue queue,
            IPythonAnalysisDispatcher dispatcher, ILogger<VideoAnalysisWorker> logger)
        {
            _queue = queue;
            _dispatcher = dispatcher;
            _logger = logger;
        }

        protected override async Task ExecuteAsync(CancellationToken cancellationToken)
        {
            while (!cancellationToken.IsCancellationRequested)
            {
                var job = await _queue.DequeueAsync(cancellationToken);

                try
                {
                    await _dispatcher.EnqueueAnalyze(job.Content, job.VideoId, cancellationToken);
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "Failed to enqueue analyze job for video {VideoId}", job.VideoId);
                }
            }
        }
    }


}
