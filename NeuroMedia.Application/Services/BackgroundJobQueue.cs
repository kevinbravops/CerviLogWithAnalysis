using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Channels;
using System.Threading.Tasks;

namespace NeuroMedia.Application.Services
{
    public class BackgroundJobQueue : IBackgroundJobQueue
    {
        private readonly Channel<AnalyzeVideoJob> _queue =
            Channel.CreateUnbounded<AnalyzeVideoJob>();

        public ValueTask EnqueueAsync(AnalyzeVideoJob job)
            => _queue.Writer.WriteAsync(job);

        public ValueTask<AnalyzeVideoJob> DequeueAsync(CancellationToken ct)
            => _queue.Reader.ReadAsync(ct);
    }

}
