using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Claims;
using System.Text;
using System.Threading.Tasks;
using AutoMapper;
using MediatR;

using Microsoft.AspNetCore.Http;
using Microsoft.EntityFrameworkCore.Update.Internal;
using Microsoft.Extensions.Logging;

using NeuroMedia.Application.Common.Helpers;
using NeuroMedia.Application.Exceptions;
using NeuroMedia.Application.Features.Questionnaires.Helpers;
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Features.Videos.Helpers;
using NeuroMedia.Application.Interfaces.Blobstorages;
using NeuroMedia.Application.Interfaces.Repositories;
using NeuroMedia.Application.Logging;
using NeuroMedia.Application.Services;
using NeuroMedia.Domain.Entities;
using NeuroMedia.Domain.Enums;

using static Microsoft.EntityFrameworkCore.DbLoggerCategory.Database;

namespace NeuroMedia.Application.Features.Videos.Commands.UploadVideoFile
{
    public record UploadVideoFileCommand(string BlobPath, IFormFile FileToUpload, ClaimsPrincipal Claims, LogRow LogRow) : IRequest<VideoInfoDto>;

    public class UploadVideoFileCommandHandler(IUnitOfWork unitOfWork, IVideoRepository videoRepository, IBlobStorage blobStorage, IMapper mapper, ILogger<UploadVideoFileCommandHandler> logger, IBackgroundJobQueue backgroundJobQueue) : IRequestHandler<UploadVideoFileCommand, VideoInfoDto>
    {
        private readonly IUnitOfWork _unitOfWork = unitOfWork;
        private readonly IVideoRepository _videoRepository = videoRepository;
        private readonly IBlobStorage _blob_storage = blobStorage;
        private readonly IMapper _mapper = mapper;
        private readonly ILogger<UploadVideoFileCommandHandler> _logger = logger;
        private readonly IBackgroundJobQueue _backgroundJobQueue = backgroundJobQueue;

        public async Task<VideoInfoDto> Handle(UploadVideoFileCommand request, CancellationToken cancellationToken)
        {
            try
            {
                var blobPath = request.BlobPath;

                var videoId = VideoHelper.GetVideoId(blobPath);
                var visitId = VideoHelper.GetVisitId(blobPath);
                var patientId = VideoHelper.GetPatientId(blobPath);
                var videoType = VideoHelper.GetVideoType(blobPath);

                var video = await _videoRepository.GetByIdAsync(videoId);
                if (video == null)
                {
                    _logger.LogWarningAndThrow404(request.LogRow, "Video not found");
                }

                if (video!.VisitId != visitId)
                {
                    _logger.LogWarningAndThrow400(request.LogRow, "Invalid visit ID");
                }

                var visit = await _unitOfWork.Repository<Visit>().GetByIdAsync(visitId);
                if (visit == null)
                {
                    _logger.LogWarningAndThrow404(request.LogRow, "Video not found");
                }

                if (visit!.PatientId != patientId)
                {
                    _logger.LogWarningAndThrow404(request.LogRow, "Invalid patient ID");
                }

                if (videoType == null)
                {
                    _logger.LogWarningAndThrow404(request.LogRow, "Invalid video type");
                }

                if (video.VideoType != videoType)
                {
            //        _logger.LogWarningAndThrow400(request.LogRow, "Wrong video type");
                }

                if (!string.IsNullOrEmpty(video!.BlobPath))
                {
                    _logger.LogWarningAndThrow400(request.LogRow, "Video already exists");
                }

                var uploadBlobPath = await UploadSingleFile(patientId, visitId, videoId, (VideoType) videoType!, request.FileToUpload, request.LogRow);

                video.BlobPath = uploadBlobPath;
                video.AnalysisState = AnalysisState.ToBeAnalyzed;
                video = VideoHelper.AutoUpdateEntries(video, request.Claims);

                await _videoRepository.UpdateAsync(video);
                await _unitOfWork.SaveAsync(cancellationToken);

                try
                {
                    var blobStream = await _blob_storage.DownloadAsync(uploadBlobPath, request.LogRow);
                    var job = new AnalyzeVideoJob(
                        Guid.NewGuid().ToString(),
                        videoId.ToString(System.Globalization.CultureInfo.InvariantCulture),
                        blobStream,
                        request.Claims.GetUserId());

                    await _backgroundJobQueue.EnqueueAsync(job);
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "Failed to enqueue analyze job for video {VideoId}", videoId);
                }

                return new VideoInfoDto
                {
                    BlobPath = uploadBlobPath,
                    VideoType = videoType,
                    Id = videoId,
                    PatientId = patientId,
                    VisitId = visitId,
                    AnalysisState = video.AnalysisState
                };
            }
            catch (Exception ex) when (ex is not ClientException)
            {
                await _unitOfWork.RollbackAsync();
                _logger.LogErrorAndThrow500(request.LogRow, $"Video upload failed", ex);
            }

            return default!;
        }

        private async Task<string> UploadSingleFile(int patientId, int visitId, int videoId, VideoType videoType, IFormFile fileToUpload, LogRow logRow)
        {
            var fileName = $"{DateTime.Now.ToFileTimeUtc()}{Path.GetExtension(fileToUpload.FileName)}";
            var blobPath = VideoHelper.GetVideoFilePath(patientId, visitId, videoId, videoType, fileName);

            using var stream = fileToUpload.OpenReadStream();
            await _blob_storage.UploadAsync(blobPath, stream, logRow: logRow);

            return blobPath;
        }
    }

}
