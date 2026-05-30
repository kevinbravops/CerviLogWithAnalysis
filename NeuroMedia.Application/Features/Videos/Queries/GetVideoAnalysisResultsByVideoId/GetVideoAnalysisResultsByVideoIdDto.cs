using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

using NeuroMedia.Application.Common.Mappings;
using NeuroMedia.Domain.Entities;

namespace NeuroMedia.Application.Features.Videos.Queries.GetVideoAnalysisResultsByVideoId
{
    public class GetVideoAnalysisResultsByVideoIdDto : IMapFrom<Video>
    {
        public string AnalysisResults { get; set; } = string.Empty;
    }
}
