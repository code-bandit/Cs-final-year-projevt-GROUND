namespace Ground.Api.Domain;

/// <summary>Moves warnings past their window end to expired (and stale drafts to cancelled) every few minutes.</summary>
public class ExpiryJob(IServiceScopeFactory scopes, ILogger<ExpiryJob> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        while (!stop.IsCancellationRequested)
        {
            try
            {
                using var scope = scopes.CreateScope();
                var n = await scope.ServiceProvider.GetRequiredService<WarningService>().ExpireDue(stop);
                if (n > 0)
                    log.LogInformation("expired {Count} warnings", n);
            }
            catch (Exception e) when (e is not OperationCanceledException)
            {
                log.LogError(e, "expiry check failed");
            }
            await Task.Delay(TimeSpan.FromMinutes(5), stop);
        }
    }
}
