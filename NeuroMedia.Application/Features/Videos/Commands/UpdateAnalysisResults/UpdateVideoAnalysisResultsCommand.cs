using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Claims;
using System.Text;
using System.Threading.Tasks;

using AutoMapper;
using AutoMapper.QueryableExtensions;

using MediatR;

using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging;

using NeuroMedia.Application.Exceptions;
using NeuroMedia.Application.Features.Patients.Queries.GetPatientById;
using NeuroMedia.Application.Features.Videos.Commands.ChangeVideoAnlysisState;
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Interfaces.Repositories;
using NeuroMedia.Application.Logging;
using NeuroMedia.Domain.Entities;
using NeuroMedia.Domain.Enums;

namespace NeuroMedia.Application.Features.Videos.Commands.UpdateAnalysisResults
{
    public record UpdateVideoAnalysisResultsCommand(int VideoId, string AnalysisResults, Roles MedicalGroup, LogRow LogRow) : IRequest<UpdateVideoAnalysisResultsDto>;

    public class UpdateVideoAnalysisResultsCommandHandler(IUnitOfWork unitOfWork, IVideoRepository videoRepository, IMapper mapper, ILogger<UpdateVideoAnalysisResultsCommandHandler> logger) : IRequestHandler<UpdateVideoAnalysisResultsCommand, UpdateVideoAnalysisResultsDto>
    {
        private readonly IUnitOfWork _unitOfWork = unitOfWork;
        private readonly IVideoRepository _videoRepository = videoRepository;
        private readonly IMapper _mapper = mapper;
        private readonly ILogger<UpdateVideoAnalysisResultsCommandHandler> _logger = logger;

        public async Task<UpdateVideoAnalysisResultsDto> Handle(UpdateVideoAnalysisResultsCommand request, CancellationToken cancellationToken)
        {

            if (request.VideoId <= 0)
            {
                _logger.LogWarningAndThrow400(request.LogRow, "Invalid request");
            }

            if (string.IsNullOrEmpty(request.AnalysisResults))
            {
                _logger.LogWarningAndThrow400(request.LogRow, "Invalid request");
            }
            try
            {
                var video = await _unitOfWork.Repository<Video>().GetByIdAsync(request.VideoId);

                if (video == null)
                {
                    _logger.LogWarningAndThrow404(request.LogRow, "Video not found");
                }

                // To save the same text(this scenario may not happen)
                if (string.Equals(video.AnalysisResults, request.AnalysisResults, StringComparison.Ordinal))
                {
                    return _mapper.Map<UpdateVideoAnalysisResultsDto>(video);
                }

                video.AnalysisResults = request.AnalysisResults;

                await _videoRepository.UpdateAsync(video);
                await _unitOfWork.SaveAsync(cancellationToken);

                return _mapper.Map<UpdateVideoAnalysisResultsDto>(video);
            }

            catch (Exception ex) when (ex is not ClientException)
            {
                _logger.LogErrorAndThrow500(request.LogRow, "Error processing the query", ex);
            }

            return default!;
        }
    }
}
