using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace NeuroMedia.Application.Services
{
    public sealed class AnalyzeVideoJob
    {
        public string JobId { get; }
        public string VideoId { get; }
        public Stream Content { get; }
        public string UserId { get; }

        public AnalyzeVideoJob(string jobId, string videoId, Stream content, string userId)
        {
            JobId = jobId;
            VideoId = videoId;
            Content = content;
            UserId = userId;
        }
    }

}
