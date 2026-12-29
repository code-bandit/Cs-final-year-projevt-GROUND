open System.Runtime.InteropServices
[<Struct; StructLayout(LayoutKind.Sequential)>]
type RLimit = val mutable cur: uint64; val mutable max: uint64
[<DllImport("libc", SetLastError=true)>]
extern int getrlimit(int resource, RLimit& rlim)
let mutable r = RLimit()
getrlimit(8, &r) |> ignore   // RLIMIT_NOFILE = 8 on macOS
printfn "dotnet process RLIMIT_NOFILE soft=%d hard=%d" r.cur r.max
