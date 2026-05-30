using NeuroMedia.Application.Common.Mappings;
using NeuroMedia.Domain.Entities;

namespace NeuroMedia.Application.Features.Videos.Commands.UpdateAnalysisResults
{
    public class UpdateVideoAnalysisResultsDto : IMapFrom<Video>
    {
        public string AnalysisResults { get; set; } = string.Empty;
    }
}
