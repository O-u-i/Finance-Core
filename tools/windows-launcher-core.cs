using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

namespace FinanceCoreLauncher
{
    public sealed class DataRootResult
    {
        public string Code { get; internal set; }
        public string Root { get; internal set; }
        public string Source { get; internal set; }
    }

    public sealed class CredentialResult
    {
        public string Code { get; internal set; }
        public string DefaultSource { get; internal set; }
    }

    public static class Configuration
    {
        public const string LauncherKey = "FINANCE_CORE_LAUNCHER_KEY";
        public const string LauncherOrigin = "FINANCE_CORE_LAUNCHER_ORIGIN";
        public const string LauncherManaged = "FINANCE_CORE_LAUNCHER_MANAGED";

        public static void RemovePrivateSettings(IDictionary<string, string> environment)
        {
            environment.Remove("FINANCE_CORE_ADMIN_TOKEN");
            environment.Remove("FINANCE_CORE_DATA_ROOT");
            environment.Remove(LauncherKey);
            environment.Remove(LauncherOrigin);
            environment.Remove(LauncherManaged);
        }

        public static CredentialResult CheckCredentials(string processValue, string userValue)
        {
            bool hasProcess = !String.IsNullOrEmpty(processValue);
            bool hasUser = !String.IsNullOrEmpty(userValue);
            return new CredentialResult
            {
                Code = !hasProcess && !hasUser ? "INPUT_REQUIRED" :
                    hasProcess && hasUser && !String.Equals(processValue, userValue, StringComparison.Ordinal)
                        ? "NEEDS_SELECTION" : "READY",
                DefaultSource = hasUser ? "User" : hasProcess ? "Process" : "Input"
            };
        }

        public static Dictionary<string, string> ChildEnvironment(IDictionary<string, string> parent,
            bool backend, string credential, string dataRoot)
        {
            var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in parent) result[item.Key] = item.Value;
            RemovePrivateSettings(result);
            if (backend)
            {
                if (String.IsNullOrEmpty(credential) || String.IsNullOrEmpty(dataRoot))
                    throw new ArgumentException("Backend configuration is incomplete.");
                result["FINANCE_CORE_ADMIN_TOKEN"] = credential;
                result["FINANCE_CORE_DATA_ROOT"] = dataRoot;
            }
            else
            {
                result["FC_UI_API_TARGET"] = "http://127.0.0.1:8788";
            }
            return result;
        }

        public static bool CheckProxy(string processValue, string userValue)
        {
            return IsLocalProxy(processValue) && IsLocalProxy(userValue);
        }

        private static bool IsLocalProxy(string value)
        {
            if (String.IsNullOrEmpty(value)) return true;
            Uri target;
            return Uri.TryCreate(value, UriKind.Absolute, out target) &&
                target.Scheme == Uri.UriSchemeHttp && target.Host == "127.0.0.1" && target.Port == 8788 &&
                target.AbsolutePath == "/" && String.IsNullOrEmpty(target.UserInfo) &&
                String.IsNullOrEmpty(target.Query) && String.IsNullOrEmpty(target.Fragment);
        }

        public static DataRootResult CheckDataRoot(string processRoot, string userRoot, string projectRoot)
        {
            var result = new DataRootResult();
            try
            {
                bool hasProcess = !String.IsNullOrEmpty(processRoot);
                bool hasUser = !String.IsNullOrEmpty(userRoot);
                if (hasUser && !hasProcess)
                {
                    result.Code = "DATA_ROOT_CONFLICT";
                    return result;
                }

                string root = hasProcess ? ResolveRoot(processRoot, projectRoot)
                    : Path.GetFullPath(Path.Combine(projectRoot, ".local-data", "v3"));
                if (hasUser && !String.Equals(root, ResolveRoot(userRoot, projectRoot), StringComparison.OrdinalIgnoreCase))
                {
                    result.Code = "DATA_ROOT_CONFLICT";
                    return result;
                }

                result.Root = root;
                result.Source = hasProcess ? "Environment" : "Default";
                result.Code = File.Exists(Path.Combine(root, "registry.sqlite3")) ? "READY" :
                    !hasProcess && CanCreateDefaultRegistry(root) ? "FIRST_RUN" : "REGISTRY_MISSING";
            }
            catch (Exception error)
            {
                if (!(error is ArgumentException) && !(error is IOException) &&
                    !(error is UnauthorizedAccessException) && !(error is NotSupportedException))
                    throw;
                result.Code = "DATA_ROOT_INVALID";
            }
            return result;
        }

        internal static bool CanCreateDefaultRegistry(string root)
        {
            // A missing Registry in a directory containing data needs human review.
            foreach (string path in new[] { root, Path.GetDirectoryName(root) })
            {
                try
                {
                    var flags = File.GetAttributes(path);
                    if ((flags & FileAttributes.ReparsePoint) != 0 || (flags & FileAttributes.Directory) == 0) return false;
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
            }
            if (!Directory.Exists(root)) return true;
            using (var entries = Directory.EnumerateFileSystemEntries(root).GetEnumerator())
                return !entries.MoveNext();
        }

        private static string ResolveRoot(string value, string projectRoot)
        {
            return Path.GetFullPath(Path.IsPathRooted(value) ? value : Path.Combine(projectRoot, value))
                .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        }
    }

    public sealed class ManagedProcess : IDisposable
    {
        private const uint CreateSuspended = 0x00000004;
        private const uint CreateNewConsole = 0x00000010;
        private const uint CreateNewProcessGroup = 0x00000200;
        private const uint CreateUnicodeEnvironment = 0x00000400;
        private const uint KillOnJobClose = 0x00002000;
        private const uint StillActive = 259;
        private static readonly object ConsoleLock = new object();
        private static readonly ConsoleControlHandler IgnoreManagedBreak = signal => signal == 1;
        private IntPtr job;
        private IntPtr process;

        public int Id { get; private set; }

        public bool HasExited
        {
            get
            {
                if (process == IntPtr.Zero) return true;
                uint code;
                if (!GetExitCodeProcess(process, out code)) throw new Win32Exception(Marshal.GetLastWin32Error());
                return code != StillActive;
            }
        }

        public bool HasActiveProcesses
        {
            get
            {
                if (job == IntPtr.Zero) return false;
                JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info;
                if (!QueryInformationJobObject(job, 1, out info,
                    (uint)Marshal.SizeOf(typeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)), IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                return info.ActiveProcesses != 0;
            }
        }

        public int ExitCode
        {
            get
            {
                uint code;
                if (process == IntPtr.Zero || !GetExitCodeProcess(process, out code))
                    throw new InvalidOperationException("Process exit status is unavailable.");
                return unchecked((int)code);
            }
        }

        public static ManagedProcess Start(string executable, string[] arguments, string workingDirectory,
            IDictionary<string, string> environment)
        {
            var child = new ManagedProcess();
            PROCESS_INFORMATION info = new PROCESS_INFORMATION();
            IntPtr environmentBlock = IntPtr.Zero;
            int environmentLength = 0;
            bool assigned = false;
            try
            {
                child.job = CreateJobObject(IntPtr.Zero, null);
                if (child.job == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
                var limits = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
                limits.BasicLimitInformation.LimitFlags = KillOnJobClose;
                if (!SetInformationJobObject(child.job, 9, ref limits,
                    (uint)Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION))))
                    throw new Win32Exception(Marshal.GetLastWin32Error());

                var entries = new List<string>();
                foreach (var item in environment)
                {
                    if (String.IsNullOrEmpty(item.Key) || item.Key.IndexOf('=') >= 0 ||
                        item.Key.IndexOf('\0') >= 0 || item.Value == null || item.Value.IndexOf('\0') >= 0)
                        throw new ArgumentException("Invalid child environment.");
                    entries.Add(item.Key + "=" + item.Value);
                }
                entries.Sort(StringComparer.OrdinalIgnoreCase);
                string values = String.Join("\0", entries.ToArray()) + "\0\0";
                environmentLength = values.Length;
                environmentBlock = Marshal.StringToHGlobalUni(values);

                var command = new StringBuilder(QuoteArgument(executable));
                foreach (string argument in arguments) command.Append(' ').Append(QuoteArgument(argument));
                var startup = new STARTUPINFO();
                startup.cb = (uint)Marshal.SizeOf(typeof(STARTUPINFO));
                startup.dwFlags = 1;
                startup.wShowWindow = 0;
                uint flags = CreateSuspended | CreateNewConsole | CreateNewProcessGroup | CreateUnicodeEnvironment;
                if (!CreateProcess(executable, command, IntPtr.Zero, IntPtr.Zero, false, flags,
                    environmentBlock, workingDirectory, ref startup, out info))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                child.process = info.hProcess;
                child.Id = unchecked((int)info.dwProcessId);
                if (!AssignProcessToJobObject(child.job, info.hProcess))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                assigned = true;
                if (ResumeThread(info.hThread) == UInt32.MaxValue)
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                return child;
            }
            catch
            {
                if (info.hProcess != IntPtr.Zero)
                {
                    if (assigned) TerminateJobObject(child.job, 1);
                    else TerminateProcess(info.hProcess, 1);
                    WaitForSingleObject(info.hProcess, 5000);
                }
                child.Dispose();
                throw;
            }
            finally
            {
                if (info.hThread != IntPtr.Zero) CloseHandle(info.hThread);
                if (environmentBlock != IntPtr.Zero)
                {
                    for (int i = 0; i < environmentLength; i++) Marshal.WriteInt16(environmentBlock, i * 2, 0);
                    Marshal.FreeHGlobal(environmentBlock);
                }
            }
        }

        public void RequestStop()
        {
            lock (ConsoleLock)
            {
                if (HasExited) return;
                FreeConsole();
                if (!AttachConsole(unchecked((uint)Id))) throw new Win32Exception(Marshal.GetLastWin32Error());
                try
                {
                    // Protect the launcher while it is attached to the child's console.
                    if (!SetConsoleCtrlHandler(IgnoreManagedBreak, true))
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    if (!GenerateConsoleCtrlEvent(1, unchecked((uint)Id)))
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                }
                finally { FreeConsole(); }
            }
        }

        public bool OwnsPort(int port)
        {
            if (job == IntPtr.Zero || port < 1 || port > 65535) return false;
            int size = 0;
            uint result = GetExtendedTcpTable(IntPtr.Zero, ref size, false, 2, 3, 0);
            if (result != 122 || size <= 0) return false;
            for (int attempt = 0; attempt < 3; attempt++)
            {
                IntPtr buffer = Marshal.AllocHGlobal(size);
                try
                {
                    result = GetExtendedTcpTable(buffer, ref size, false, 2, 3, 0);
                    if (result == 122) continue;
                    if (result != 0) return false;
                    int count = Marshal.ReadInt32(buffer);
                    int rowSize = Marshal.SizeOf(typeof(MIB_TCPROW_OWNER_PID));
                    bool found = false;
                    for (int i = 0; i < count; i++)
                    {
                        IntPtr address = IntPtr.Add(buffer, 4 + i * rowSize);
                        var row = (MIB_TCPROW_OWNER_PID)Marshal.PtrToStructure(address, typeof(MIB_TCPROW_OWNER_PID));
                        int localPort = (int)(((row.LocalPort & 0xff) << 8) | ((row.LocalPort >> 8) & 0xff));
                        if (localPort != port) continue;
                        found = true;
                        IntPtr owner = OpenProcess(0x1000, false, row.OwningPid);
                        if (owner == IntPtr.Zero) return false;
                        try
                        {
                            bool inJob;
                            if (!IsProcessInJob(owner, job, out inJob) || !inJob) return false;
                        }
                        finally { CloseHandle(owner); }
                    }
                    return found;
                }
                finally { Marshal.FreeHGlobal(buffer); }
            }
            return false;
        }

        public void ForceStop()
        {
            if (job != IntPtr.Zero && !TerminateJobObject(job, 1))
                throw new Win32Exception(Marshal.GetLastWin32Error());
        }

        public void Dispose()
        {
            if (job != IntPtr.Zero) { CloseHandle(job); job = IntPtr.Zero; }
            if (process != IntPtr.Zero) { CloseHandle(process); process = IntPtr.Zero; }
        }

        private static string QuoteArgument(string value)
        {
            var result = new StringBuilder("\"");
            int slashes = 0;
            foreach (char character in value)
            {
                if (character == '\\') { slashes++; continue; }
                if (character == '"')
                {
                    result.Append('\\', slashes * 2 + 1).Append('"');
                }
                else
                {
                    result.Append('\\', slashes).Append(character);
                }
                slashes = 0;
            }
            return result.Append('\\', slashes * 2).Append('"').ToString();
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct STARTUPINFO
        {
            public uint cb;
            public string lpReserved, lpDesktop, lpTitle;
            public uint dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public ushort wShowWindow, cbReserved2;
            public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESS_INFORMATION
        {
            public IntPtr hProcess, hThread;
            public uint dwProcessId, dwThreadId;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        {
            public long TotalUserTime, TotalKernelTime, ThisPeriodTotalUserTime, ThisPeriodTotalKernelTime;
            public uint TotalPageFaultCount, TotalProcesses, ActiveProcesses, TotalTerminatedProcesses;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
            public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct MIB_TCPROW_OWNER_PID
        {
            public uint State, LocalAddress, LocalPort, RemoteAddress, RemotePort, OwningPid;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr job, int infoClass,
            ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION info, uint size);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool QueryInformationJobObject(IntPtr job, int infoClass,
            out JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info, uint size, IntPtr returnLength);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateProcess(string application, StringBuilder command, IntPtr processAttributes,
            IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string currentDirectory,
            ref STARTUPINFO startup, out PROCESS_INFORMATION processInformation);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint ResumeThread(IntPtr thread);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool TerminateJobObject(IntPtr job, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool TerminateProcess(IntPtr process, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool GetExitCodeProcess(IntPtr process, out uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool FreeConsole();
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(uint processId);
        private delegate bool ConsoleControlHandler(uint signal);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetConsoleCtrlHandler(ConsoleControlHandler handler, bool add);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool GenerateConsoleCtrlEvent(uint controlEvent, uint processGroupId);
        [DllImport("iphlpapi.dll", SetLastError = true)]
        private static extern uint GetExtendedTcpTable(IntPtr table, ref int size, bool order,
            int addressFamily, int tableClass, uint reserved);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint access, bool inheritHandle, uint processId);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
    }

    public sealed class LaunchSpecification
    {
        public string ProjectRoot { get; set; }
        public string DataRoot { get; set; }
        public bool InitializeRegistry { get; set; }
        public string BackendExecutable { get; set; }
        public string[] BackendArguments { get; set; }
        public IDictionary<string, string> BackendEnvironment { get; set; }
        public int BackendPort { get; set; }
        public string FrontendExecutable { get; set; }
        public string[] FrontendArguments { get; set; }
        public IDictionary<string, string> FrontendEnvironment { get; set; }
        public int FrontendPort { get; set; }
    }

    public sealed class LauncherStatus
    {
        public string Backend { get; internal set; }
        public string Frontend { get; internal set; }
        public string ErrorCode { get; internal set; }
        public bool CanStart { get; internal set; }
        public bool CanStop { get; internal set; }
        public bool CanOpen { get; internal set; }
    }

    public sealed class LauncherController : IDisposable
    {
        private readonly object gate = new object();
        private ManagedProcess backend, frontend;
        private int backendPort = 8788, frontendPort = 5174;
        private string errorCode = "";
        private string launcherKey;

        public LauncherController() { }

        public LauncherController(int backendPort, int frontendPort)
        {
            this.backendPort = backendPort;
            this.frontendPort = frontendPort;
        }

        public string Start(LaunchSpecification specification, int timeoutMilliseconds)
        {
            lock (gate)
            {
                DisposeInactive();
                if (backend != null || frontend != null) return errorCode = "ALREADY_RUNNING";
                if (specification == null || timeoutMilliseconds <= 0 ||
                    specification.BackendPort < 1 || specification.BackendPort > 65535 ||
                    specification.FrontendPort < 1 || specification.FrontendPort > 65535 ||
                    specification.BackendPort == specification.FrontendPort)
                    return errorCode = "CONFIGURATION_INVALID";
                backendPort = specification.BackendPort;
                frontendPort = specification.FrontendPort;
                if (String.IsNullOrEmpty(specification.DataRoot) ||
                    (specification.InitializeRegistry
                        ? !String.Equals(specification.DataRoot, Path.GetFullPath(Path.Combine(specification.ProjectRoot, ".local-data", "v3")),
                                StringComparison.OrdinalIgnoreCase) || !Configuration.CanCreateDefaultRegistry(specification.DataRoot)
                        : !File.Exists(Path.Combine(specification.DataRoot, "registry.sqlite3"))))
                    return errorCode = "REGISTRY_MISSING";
                if (PortInUse(backendPort) || PortInUse(frontendPort)) return errorCode = "PORT_IN_USE";

                string failure = "BACKEND_START_FAILED";
                try
                {
                    var key = new byte[32];
                    using (var random = RandomNumberGenerator.Create()) random.GetBytes(key);
                    launcherKey = BitConverter.ToString(key).Replace("-", "").ToLowerInvariant();
                    var environment = new Dictionary<string, string>(specification.BackendEnvironment, StringComparer.OrdinalIgnoreCase);
                    environment[Configuration.LauncherKey] = launcherKey;
                    environment[Configuration.LauncherOrigin] = "http://127.0.0.1:" + frontendPort;
                    backend = ManagedProcess.Start(specification.BackendExecutable, specification.BackendArguments,
                        specification.ProjectRoot, environment);
                    if (!WaitForReady(backend, backendPort, true, timeoutMilliseconds))
                        failure = "BACKEND_NOT_READY";
                    else
                    {
                        failure = "FRONTEND_START_FAILED";
                        var frontendEnvironment = new Dictionary<string, string>(specification.FrontendEnvironment, StringComparer.OrdinalIgnoreCase);
                        Configuration.RemovePrivateSettings(frontendEnvironment);
                        frontendEnvironment[Configuration.LauncherManaged] = "1";
                        frontend = ManagedProcess.Start(specification.FrontendExecutable, specification.FrontendArguments,
                            specification.ProjectRoot, frontendEnvironment);
                        if (WaitForReady(frontend, frontendPort, false, timeoutMilliseconds) &&
                            IsReady(backend, backendPort, true))
                        {
                            errorCode = "";
                            return "READY";
                        }
                        failure = "FRONTEND_NOT_READY";
                    }
                }
                catch (Exception)
                {
                    // Child output and exception messages may contain private configuration.
                }
                string stopped = StopInternal(10000, false);
                return errorCode = stopped == "STOPPED" ? failure : failure + "_CLEANUP_INCOMPLETE";
            }
        }

        public string BrowserUrl()
        {
            lock (gate)
            {
                if (!Status().CanOpen) return null;
                string url = "http://127.0.0.1:" + frontendPort + "/";
                if (backend == null && frontend == null) return url;

                var request = CreateLocalRequest(backendPort, "/api/v3/_launcher/ticket", 3000);
                request.Method = "POST";
                request.ContentLength = 0;
                request.Headers[HttpRequestHeader.Authorization] = "Bearer " + launcherKey;
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.ASCII))
                {
                    var buffer = new char[65];
                    int length = reader.ReadBlock(buffer, 0, buffer.Length);
                    string ticket = new string(buffer, 0, length);
                    if (response.StatusCode != HttpStatusCode.OK || !Regex.IsMatch(ticket, @"\A[0-9a-f]{64}\z"))
                        throw new InvalidOperationException("The launcher sign-in ticket was invalid.");
                    if (!backend.OwnsPort(backendPort) || !frontend.OwnsPort(frontendPort)) return null;
                    return url + "#launch=" + ticket;
                }
            }
        }

        public string Stop(int timeoutMilliseconds)
        {
            lock (gate)
            {
                string result = StopInternal(timeoutMilliseconds, false);
                if (result == "STOPPED") errorCode = "";
                else errorCode = result;
                return result;
            }
        }

        public string ForceStop(int timeoutMilliseconds)
        {
            lock (gate)
            {
                string result = StopInternal(timeoutMilliseconds, true);
                if (result == "STOPPED") errorCode = "";
                else errorCode = result;
                return result;
            }
        }

        public string WaitForStop(int timeoutMilliseconds)
        {
            lock (gate)
            {
                string result = WaitInternal(timeoutMilliseconds);
                if (result == "STOPPED") errorCode = "";
                else errorCode = result;
                return result;
            }
        }

        public LauncherStatus Status()
        {
            lock (gate)
            {
                DisposeInactive();
                bool backendReady = IsReady(backend, backendPort, true);
                bool frontendReady = IsReady(frontend, frontendPort, false);
                bool backendReachable = IsReachable(backend, backendPort, true);
                bool frontendReachable = IsReachable(frontend, frontendPort, false);
                bool hasManaged = backend != null || frontend != null;
                return new LauncherStatus
                {
                    Backend = Describe(backend, backendPort, backendReady, backendReachable),
                    Frontend = Describe(frontend, frontendPort, frontendReady, frontendReachable),
                    ErrorCode = errorCode,
                    CanStart = !hasManaged,
                    CanStop = hasManaged,
                    CanOpen = hasManaged ? backendReady && frontendReady : backendReachable && frontendReachable
                };
            }
        }

        public static bool PortInUse(int port)
        {
            try
            {
                foreach (var endpoint in IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners())
                    if (endpoint.Port == port) return true;
                return false;
            }
            catch (Exception) { return true; }
        }

        public void Dispose()
        {
            lock (gate)
            {
                if (backend != null) { backend.Dispose(); backend = null; }
                if (frontend != null) { frontend.Dispose(); frontend = null; }
                launcherKey = null;
            }
        }

        private string StopInternal(int timeoutMilliseconds, bool force)
        {
            foreach (var child in new[] { backend, frontend })
            {
                if (child == null) continue;
                try { if (force) child.ForceStop(); else child.RequestStop(); }
                catch (Exception) { }
            }
            return WaitInternal(timeoutMilliseconds);
        }

        private string WaitInternal(int timeoutMilliseconds)
        {
            var timer = Stopwatch.StartNew();
            do
            {
                DisposeInactive();
                if (backend == null && frontend == null) return "STOPPED";
                Thread.Sleep(50);
            } while (timer.ElapsedMilliseconds < timeoutMilliseconds);
            return "STOP_TIMEOUT";
        }

        private void DisposeInactive()
        {
            if (backend != null && !backend.HasActiveProcesses) { backend.Dispose(); backend = null; }
            if (frontend != null && !frontend.HasActiveProcesses) { frontend.Dispose(); frontend = null; }
            if (backend == null) launcherKey = null;
        }

        private static bool WaitForReady(ManagedProcess child, int port, bool isBackend, int timeoutMilliseconds)
        {
            var timer = Stopwatch.StartNew();
            do
            {
                if (child.HasExited) return false;
                if (IsReady(child, port, isBackend)) return true;
                Thread.Sleep(100);
            } while (timer.ElapsedMilliseconds < timeoutMilliseconds);
            return false;
        }

        private static bool IsReady(ManagedProcess child, int port, bool isBackend)
        {
            if (child == null || child.HasExited || !child.OwnsPort(port)) return false;
            return ProbeEndpoint(port, isBackend);
        }

        private static bool IsReachable(ManagedProcess child, int port, bool isBackend)
        {
            if (child != null) return IsReady(child, port, isBackend);
            return PortInUse(port) && ProbeEndpoint(port, isBackend);
        }

        private static bool ProbeEndpoint(int port, bool isBackend)
        {
            try
            {
                string route = isBackend ? "/api/v3/health" : "/";
                var request = CreateLocalRequest(port, route, 1000);
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                {
                    if (response.StatusCode != HttpStatusCode.OK) return false;
                    char[] buffer = new char[65537];
                    int length = 0;
                    while (length < buffer.Length)
                    {
                        int read = reader.Read(buffer, length, buffer.Length - length);
                        if (read == 0) break;
                        length += read;
                    }
                    if (length == buffer.Length) return false;
                    string body = new string(buffer, 0, length);
                    if (!isBackend) return body.Contains("/demo/src/main.jsx");
                    var payload = new JavaScriptSerializer().DeserializeObject(body) as Dictionary<string, object>;
                    return payload != null && payload.ContainsKey("service") && payload.ContainsKey("status") &&
                        Object.Equals(payload["service"], "finance-core") && Object.Equals(payload["status"], "ok");
                }
            }
            catch (Exception) { return false; }
        }

        private static HttpWebRequest CreateLocalRequest(int port, string route, int timeout)
        {
            var request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + route);
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = timeout;
            request.ReadWriteTimeout = timeout;
            return request;
        }

        private static string Describe(ManagedProcess child, int port, bool ready, bool reachable)
        {
            if (ready) return "Ready (managed)";
            if (child != null) return "Unavailable (managed)";
            if (reachable) return "Reachable (not managed)";
            if (!PortInUse(port)) return "Stopped";
            try
            {
                using (var connection = new TcpClient())
                {
                    var pending = connection.BeginConnect(IPAddress.Loopback, port, null, null);
                    using (pending.AsyncWaitHandle)
                    {
                        if (pending.AsyncWaitHandle.WaitOne(300))
                        {
                            connection.EndConnect(pending);
                            return "Port in use (not managed)";
                        }
                    }
                }
            }
            catch (Exception) { }
            return "Port in use (not managed)";
        }
    }
}
