using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

using NeuroMedia.Application.Common.Mappings;
using NeuroMedia.Application.Features.Videos.Helpers;
using NeuroMedia.Domain.Entities;
using NeuroMedia.Domain.Enums;

namespace NeuroMedia.Application.Features.Videos.Commands.UpdateVideoAnlysisState
{
    public class UpdateVideoAnalysisStateDto : IMapFrom<Video>
    {
        public AnalysisState? AnalysisState { get; set; }
    }
}
