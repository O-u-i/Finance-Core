using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using FinanceCoreLauncher;
using System.Windows.Forms;

public sealed class SyntheticLauncherHost : ILauncherHost
{
    public readonly Dictionary<string, string> ProcessValues = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    public readonly Dictionary<string, string> UserValues = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    public int OpenCount;
    public string LastUrl;
    public string RegisteredCredential;
    public int RegistrationCount;
    public bool CredentialReadFails;

    public string ProcessValue(string name) { return ProcessValues.ContainsKey(name) ? ProcessValues[name] : null; }
    public string UserValue(string name) { return UserValues.ContainsKey(name) ? UserValues[name] : null; }
    public IDictionary<string, string> ProcessEnvironment() { return new Dictionary<string, string>(ProcessValues, StringComparer.OrdinalIgnoreCase); }
    public string ReadRegisteredCredential()
    {
        if (CredentialReadFails) throw new InvalidOperationException();
        return RegisteredCredential;
    }
    public void RegisterCredential(string value)
    {
        if (RegisteredCredential != null) throw new InvalidOperationException();
        RegisteredCredential = value;
        RegistrationCount++;
    }
    public void OpenUrl(string url) { LastUrl = url; OpenCount++; }
}

public static class LauncherDpiFixture
{
    [DllImport("user32.dll")]
    public static extern uint GetDpiForWindow(IntPtr handle);
    [DllImport("user32.dll")]
    public static extern uint GetDpiForSystem();
}

public sealed class SyntheticLauncherPrompts : ILauncherPrompts
{
    public bool StopAnswer = true;
    public int StopConfirmCount;
    public bool ForceAnswer = true;
    public int TimeoutCount;
    public int ForceConfirmCount;
    public int CredentialPromptCount;
    public int SourcePromptCount;
    public string NextCredential;
    public CredentialSource NextSource = CredentialSource.User;
    public SyntheticLauncherHost HostToMutate;
    public bool MutateRootOnChoice;
    public readonly Queue<StopChoice> TimeoutChoices = new Queue<StopChoice>();
    public bool ConfirmStop(IWin32Window owner) { StopConfirmCount++; return StopAnswer; }
    public StopChoice ChooseStopTimeout(IWin32Window owner) { TimeoutCount++; return TimeoutChoices.Count == 0 ? StopChoice.Cancel : TimeoutChoices.Dequeue(); }
    public bool ConfirmForceStop(IWin32Window owner) { ForceConfirmCount++; return ForceAnswer; }
    public string RequestCredential(IWin32Window owner) { CredentialPromptCount++; return NextCredential; }
    public CredentialSource ChooseCredentialSource(IWin32Window owner)
    {
        SourcePromptCount++;
        if (MutateRootOnChoice) HostToMutate.ProcessValues["FINANCE_CORE_DATA_ROOT"] += "-changed";
        return NextSource;
    }
}
