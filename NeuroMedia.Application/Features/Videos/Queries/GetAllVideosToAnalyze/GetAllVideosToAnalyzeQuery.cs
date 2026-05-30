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
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Interfaces.Repositories;
using NeuroMedia.Application.Logging;
using NeuroMedia.Domain.Entities;
using NeuroMedia.Domain.Enums;

namespace NeuroMedia.Application.Features.Videos.Queries.GetAllVideosToAnalyze
{
    public record GetAllVideosToAnalyzeQuery(Roles medicalGroup, LogRow LogRow) : IRequest<List<VideoInfoDto>>;

    public class GetVideoAnalysisResultsByVideoIdHandler(IUnitOfWork unitOfWork, IMapper mapper, ILogger<GetVideoAnalysisResultsByVideoIdHandler> logger) : IRequestHandler<GetAllVideosToAnalyzeQuery, List<VideoInfoDto>>
    {
        private readonly IUnitOfWork _unitOfWork = unitOfWork;
        private readonly IMapper _mapper = mapper;
        private readonly ILogger<GetVideoAnalysisResultsByVideoIdHandler> _logger = logger;

        public async Task<List<VideoInfoDto>> Handle(GetAllVideosToAnalyzeQuery request, CancellationToken cancellationToken)
        {
            try
            {
                var results = await _unitOfWork.Repository<Video>().Entities
                   .Where(_ => _.AnalysisState == AnalysisState.ToBeAnalyzed)
                   .IgnoreQueryFilters()
                   .ProjectTo<VideoInfoDto>(_mapper.ConfigurationProvider)
                   .ToListAsync(cancellationToken);

                if (results == null)
                {
                    return [];
                }

                return results;
            }
            catch (Exception ex) when (ex is not ClientException)
            {
                _logger.LogErrorAndThrow500(request.LogRow, "Error processing the query", ex);
            }

            return [];
        }
    }
}
