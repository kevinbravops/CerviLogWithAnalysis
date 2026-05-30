using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace NeuroMedia.Application.Services
{
    public interface IBackgroundJobQueue
    {
        ValueTask EnqueueAsync(AnalyzeVideoJob job);
        ValueTask<AnalyzeVideoJob> DequeueAsync(CancellationToken ct);
    }

}
