using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Claims;
using System.Text;
using System.Threading.Tasks;

using AutoMapper;

using MediatR;

using Microsoft.Extensions.Logging;

using NeuroMedia.Application.Common.Helpers;
using NeuroMedia.Application.Exceptions;
using NeuroMedia.Application.Features.Patients.Commands.UpdatePatient;
using NeuroMedia.Application.Features.Videos.Commands.UpdateVideoAnlysisState;
using NeuroMedia.Application.Features.Videos.Dtos;
using NeuroMedia.Application.Interfaces.Repositories;
using NeuroMedia.Application.Logging;
using NeuroMedia.Domain.Enums;

namespace NeuroMedia.Application.Features.Videos.Commands.ChangeVideoAnlysisState
{
    public record UpdateVideoAnalysisStateCommand(int Id, AnalysisState AnalysisState, LogRow LogRow) : IRequest<UpdateVideoAnalysisStateDto>;

    public class UpdateVideoAnalysisStateCommandHandler(IUnitOfWork unitOfWork, IVideoRepository videoRepository, IMapper mapper, ILogger<UpdateVideoAnalysisStateCommand> logger) : IRequestHandler<UpdateVideoAnalysisStateCommand, UpdateVideoAnalysisStateDto>
    {
        private readonly IUnitOfWork _unitOfWork = unitOfWork;
        private readonly IVideoRepository _videoRepository = videoRepository;
        private readonly IMapper _mapper = mapper;
        private readonly ILogger<UpdateVideoAnalysisStateCommand> _logger = logger;

        public async Task<UpdateVideoAnalysisStateDto> Handle(UpdateVideoAnalysisStateCommand command, CancellationToken cancellationToken)
        {
            try
            {
                var video = await _videoRepository.GetByIdIncludeVisitAsync(command.Id);

                if (video == null)
                {
                    _logger.LogWarningAndThrow404(command.LogRow, "Video not found");
                }

                if (video.AnalysisState == command.AnalysisState)
                {
                    return _mapper.Map<UpdateVideoAnalysisStateDto>(video);

                }
                video.AnalysisState = command.AnalysisState;

                await _videoRepository.UpdateAsync(video);
                await _unitOfWork.SaveAsync(cancellationToken);

                return _mapper.Map<UpdateVideoAnalysisStateDto>(video);
            }
            catch (Exception ex) when (ex is not ClientException)
            {
                _logger.LogErrorAndThrow500(command.LogRow, "Video update failed", ex);
            }

            return default!;
        }
    }
}
