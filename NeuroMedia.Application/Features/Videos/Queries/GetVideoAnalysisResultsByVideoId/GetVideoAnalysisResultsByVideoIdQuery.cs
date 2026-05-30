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
using NeuroMedia.Application.Features.Videos.Commands.UpdateAnalysisResults;
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Interfaces.Repositories;
using NeuroMedia.Application.Logging;
using NeuroMedia.Domain.Entities;
using NeuroMedia.Domain.Enums;

using static Microsoft.EntityFrameworkCore.DbLoggerCategory;

namespace NeuroMedia.Application.Features.Videos.Queries.GetVideoAnalysisResultsByVideoId
{
    public record GetVideoAnalysisResultsByVideoIdQuery(int VideoId, Roles MedicalGroup, LogRow LogRow) : IRequest<GetVideoAnalysisResultsByVideoIdDto>;

    public class GetVideoAnalysisResultsByVideoIdHandler(IUnitOfWork unitOfWork, IMapper mapper, ILogger<GetVideoAnalysisResultsByVideoIdHandler> logger) : IRequestHandler<GetVideoAnalysisResultsByVideoIdQuery, GetVideoAnalysisResultsByVideoIdDto>
    {
        private readonly IUnitOfWork _unitOfWork = unitOfWork;
        private readonly IMapper _mapper = mapper;
        private readonly ILogger<GetVideoAnalysisResultsByVideoIdHandler> _logger = logger;

        public async Task<GetVideoAnalysisResultsByVideoIdDto> Handle(GetVideoAnalysisResultsByVideoIdQuery request, CancellationToken cancellationToken)
        {

            if (request.VideoId <= 0)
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

                return _mapper.Map<GetVideoAnalysisResultsByVideoIdDto>(video);

            }

            catch (Exception ex) when (ex is not ClientException)
            {
                _logger.LogErrorAndThrow500(request.LogRow, "Error processing the query", ex);
            }

            return default!;
        }
    }
}
