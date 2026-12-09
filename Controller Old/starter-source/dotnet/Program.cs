//this one is just a testt
var app = WebApplication.CreateBuilder(args).Build();
// ASP.NET Core generates the time when it handles the request.
app.MapGet("/", () => $"Hello from UCS C# at {DateTime.UtcNow:HH:mm:ss} UTC");
app.Run();
