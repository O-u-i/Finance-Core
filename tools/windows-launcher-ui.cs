using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace FinanceCoreLauncher
{
    public sealed class LauncherInstance : IDisposable
    {
        private readonly System.Threading.Mutex mutex;
        public bool IsOwner { get; private set; }
        public uint ActivationMessage { get; private set; }

        public LauncherInstance(string key)
        {
            bool created;
            mutex = new System.Threading.Mutex(true, "Local\\FinanceCoreLauncher-" + key, out created);
            IsOwner = created;
            ActivationMessage = RegisterWindowMessage("FinanceCoreLauncher.Activate." + key);
            if (ActivationMessage == 0) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        }

        public void ActivateExisting()
        {
            AllowSetForegroundWindow(UInt32.MaxValue);
            PostMessage(new IntPtr(0xffff), ActivationMessage, IntPtr.Zero, IntPtr.Zero);
        }

        public void Dispose()
        {
            if (IsOwner) { mutex.ReleaseMutex(); IsOwner = false; }
            mutex.Dispose();
        }

        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint RegisterWindowMessage(string value);
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool PostMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool AllowSetForegroundWindow(uint processId);
    }

    public interface ILauncherHost
    {
        string ProcessValue(string name);
        string UserValue(string name);
        IDictionary<string, string> ProcessEnvironment();
        void OpenUrl(string url);
    }

    public sealed class WindowsLauncherHost : ILauncherHost
    {
        public string ProcessValue(string name) { return Environment.GetEnvironmentVariable(name, EnvironmentVariableTarget.Process); }
        public string UserValue(string name) { return Environment.GetEnvironmentVariable(name, EnvironmentVariableTarget.User); }

        public IDictionary<string, string> ProcessEnvironment()
        {
            var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            foreach (DictionaryEntry item in Environment.GetEnvironmentVariables(EnvironmentVariableTarget.Process))
            {
                string name = item.Key as string, value = item.Value as string;
                if (!String.IsNullOrEmpty(name) && name.IndexOf('=') < 0 && value != null) result[name] = value;
            }
            return result;
        }

        public void OpenUrl(string url)
        {
            var info = BrowserStartInfo(Environment.GetFolderPath(Environment.SpecialFolder.Windows), url, ProcessEnvironment());
            if (Process.Start(info) == null) throw new InvalidOperationException("Browser could not be opened.");
        }

        public static ProcessStartInfo BrowserStartInfo(string windowsDirectory, string url, IDictionary<string, string> parent)
        {
            if (!String.Equals(url, "http://127.0.0.1:5174/", StringComparison.Ordinal))
                throw new ArgumentException("Only the managed local frontend can be opened.");
            var info = new ProcessStartInfo(Path.Combine(windowsDirectory, "explorer.exe"), url)
            {
                UseShellExecute = false,
                CreateNoWindow = true
            };
            info.EnvironmentVariables.Clear();
            foreach (var item in parent)
            {
                if (String.Equals(item.Key, "FINANCE_CORE_ADMIN_TOKEN", StringComparison.OrdinalIgnoreCase) ||
                    String.Equals(item.Key, "FINANCE_CORE_DATA_ROOT", StringComparison.OrdinalIgnoreCase)) continue;
                info.EnvironmentVariables[item.Key] = item.Value;
            }
            return info;
        }

    }

    public static class LauncherApp
    {
        public static void Run(string projectRoot)
        {
            using (var identity = WindowsIdentity.GetCurrent())
            using (var instance = new LauncherInstance(identity.User.Value))
            {
                if (!instance.IsOwner) { instance.ActivateExisting(); return; }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (var form = new LauncherForm(projectRoot, new WindowsLauncherHost(), null))
                {
                    form.ActivationMessage = instance.ActivationMessage;
                    Application.Run(form);
                }
            }
        }
    }

    public enum StopChoice { Wait, Retry, Force, Cancel }
    public enum CredentialSource { User, Process, Input, Cancel }

    public sealed class CredentialInput
    {
        public string Value { get; set; }
    }

    public interface ILauncherPrompts
    {
        bool ConfirmStop(IWin32Window owner);
        StopChoice ChooseStopTimeout(IWin32Window owner);
        bool ConfirmForceStop(IWin32Window owner);
        CredentialInput RequestCredential(IWin32Window owner);
        CredentialSource ChooseCredentialSource(IWin32Window owner);
    }

    public sealed class WindowsLauncherPrompts : ILauncherPrompts
    {
        public bool ConfirmStop(IWin32Window owner)
        {
            return MessageBox.Show(owner, "Stop Finance Core? Finish any saves first. Active requests may be interrupted.",
                "Stop Finance Core", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }

        public StopChoice ChooseStopTimeout(IWin32Window owner)
        {
            using (var dialog = new StopTimeoutDialog())
            {
                return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.Choice : StopChoice.Cancel;
            }
        }

        public bool ConfirmForceStop(IWin32Window owner)
        {
            return MessageBox.Show(owner, "Force stop the remaining services? In-progress saves may be interrupted.",
                "Force Stop", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }

        public CredentialInput RequestCredential(IWin32Window owner)
        {
            using (var dialog = new CredentialDialog())
                return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.Input : null;
        }

        public CredentialSource ChooseCredentialSource(IWin32Window owner)
        {
            using (var dialog = new CredentialSourceDialog())
                return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.Source : CredentialSource.Cancel;
        }

    }

    internal sealed class CredentialDialog : Form
    {
        private readonly TextBox value;
        private readonly Label error;
        public CredentialInput Input { get; private set; }

        public CredentialDialog()
        {
            Text = "Administrator Credential";
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MinimizeBox = false;
            MaximizeBox = false;
            ClientSize = new Size(460, 190);
            Font = new Font("Segoe UI", 10, FontStyle.Regular, GraphicsUnit.Point);
            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(18), RowCount = 5, ColumnCount = 1 };
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
            layout.Controls.Add(new Label { Text = "Administrator token", Dock = DockStyle.Fill }, 0, 0);
            value = new TextBox { Dock = DockStyle.Fill, UseSystemPasswordChar = true, AccessibleName = "Administrator token" };
            layout.Controls.Add(value, 0, 1);
            var show = new CheckBox { Text = "Show token", AutoSize = true };
            show.CheckedChanged += delegate { value.UseSystemPasswordChar = !show.Checked; };
            layout.Controls.Add(show, 0, 2);
            error = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
            layout.Controls.Add(error, 0, 3);
            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false };
            var use = new Button { Text = "Use for session", Width = 135, Height = 30 };
            var cancel = new Button { Text = "Cancel", Width = 100, Height = 30, DialogResult = DialogResult.Cancel };
            use.Click += delegate { Accept(); };
            buttons.Controls.Add(use);
            buttons.Controls.Add(cancel);
            layout.Controls.Add(buttons, 0, 4);
            Controls.Add(layout);
            AcceptButton = use;
            CancelButton = cancel;
        }

        private void Accept()
        {
            if (String.IsNullOrEmpty(value.Text)) { error.Text = "Enter a credential."; return; }
            Input = new CredentialInput { Value = value.Text };
            value.Clear();
            DialogResult = DialogResult.OK;
            Close();
        }
    }

    internal sealed class CredentialSourceDialog : Form
    {
        private readonly RadioButton user, process, input;
        public CredentialSource Source { get; private set; }

        public CredentialSourceDialog()
        {
            Text = "Choose Credential Source";
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MinimizeBox = false;
            MaximizeBox = false;
            ClientSize = new Size(500, 210);
            Font = new Font("Segoe UI", 10, FontStyle.Regular, GraphicsUnit.Point);
            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(18), RowCount = 5, ColumnCount = 1 };
            for (int i = 0; i < 4; i++) layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.Controls.Add(new Label { Text = "Credential sources differ. Choose one:", Dock = DockStyle.Fill }, 0, 0);
            user = new RadioButton { Text = "Windows user environment", Checked = true, AutoSize = true };
            process = new RadioButton { Text = "Inherited process environment", AutoSize = true };
            input = new RadioButton { Text = "Enter a different credential", AutoSize = true };
            layout.Controls.Add(user, 0, 1);
            layout.Controls.Add(process, 0, 2);
            layout.Controls.Add(input, 0, 3);
            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill };
            var accept = new Button { Text = "Continue", Width = 100, Height = 30 };
            var cancel = new Button { Text = "Cancel", Width = 100, Height = 30, DialogResult = DialogResult.Cancel };
            accept.Click += delegate
            {
                Source = user.Checked ? CredentialSource.User : process.Checked ? CredentialSource.Process : CredentialSource.Input;
                DialogResult = DialogResult.OK;
                Close();
            };
            buttons.Controls.Add(accept);
            buttons.Controls.Add(cancel);
            layout.Controls.Add(buttons, 0, 4);
            Controls.Add(layout);
            AcceptButton = accept;
            CancelButton = cancel;
        }
    }

    internal sealed class StopTimeoutDialog : Form
    {
        public StopChoice Choice { get; private set; }

        public StopTimeoutDialog()
        {
            Text = "Services Still Running";
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MinimizeBox = false;
            MaximizeBox = false;
            ClientSize = new Size(540, 150);
            Font = SystemFonts.MessageBoxFont;
            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16), RowCount = 2, ColumnCount = 1 };
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
            layout.Controls.Add(new Label
            {
                Dock = DockStyle.Fill,
                Text = "Some services have not stopped. Wait longer, retry, or explicitly force stop them.",
                TextAlign = ContentAlignment.MiddleLeft
            }, 0, 0);
            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false };
            AddChoice(buttons, "Wait", StopChoice.Wait);
            AddChoice(buttons, "Retry", StopChoice.Retry);
            AddChoice(buttons, "Force Stop", StopChoice.Force);
            AddChoice(buttons, "Cancel", StopChoice.Cancel);
            layout.Controls.Add(buttons, 0, 1);
            Controls.Add(layout);
        }

        private void AddChoice(FlowLayoutPanel panel, string text, StopChoice choice)
        {
            var button = new Button { Text = text, Width = 105, Height = 30 };
            button.Click += delegate { Choice = choice; DialogResult = DialogResult.OK; Close(); };
            panel.Controls.Add(button);
            if (choice == StopChoice.Wait) AcceptButton = button;
            if (choice == StopChoice.Cancel) CancelButton = button;
        }
    }

    public sealed class LauncherForm : Form
    {
        private readonly string projectRoot;
        private readonly ILauncherHost host;
        private readonly LaunchSpecification template;
        private readonly ILauncherPrompts prompts;
        private readonly int stopTimeoutMilliseconds;
        private readonly LauncherController controller;
        private readonly Label credentialStatus, dataStatus, backendStatus, frontendStatus, messageStatus;
        private readonly Button startButton, stopButton, refreshButton, openButton, credentialButton;
        private readonly PictureBox brandLogo;
        private Icon brandIcon;
        private readonly Timer statusTimer;
        private readonly bool highContrast;
        private static readonly Color Paper = ColorTranslator.FromHtml("#F7F8F5");
        private static readonly Color Ink = ColorTranslator.FromHtml("#101412");
        private static readonly Color Muted = ColorTranslator.FromHtml("#53605A");
        private static readonly Color Accent = ColorTranslator.FromHtml("#3D647C");
        private static readonly Color Line = ColorTranslator.FromHtml("#D9DFDA");
        private bool busy;
        private bool allowClose;
        private bool refreshing;
        private bool observedReady;
        private int stateGeneration;
        private string temporaryCredential;
        public uint ActivationMessage { get; set; }

        public LauncherForm(string projectRoot, ILauncherHost host, LaunchSpecification template)
            : this(projectRoot, host, template, new WindowsLauncherPrompts()) { }

        public LauncherForm(string projectRoot, ILauncherHost host, LaunchSpecification template, ILauncherPrompts prompts)
            : this(projectRoot, host, template, prompts, 10000) { }

        public LauncherForm(string projectRoot, ILauncherHost host, LaunchSpecification template, ILauncherPrompts prompts,
            int stopTimeoutMilliseconds)
        {
            this.projectRoot = projectRoot;
            this.host = host;
            this.template = template;
            this.prompts = prompts;
            this.stopTimeoutMilliseconds = stopTimeoutMilliseconds;
            controller = template == null ? new LauncherController() :
                new LauncherController(template.BackendPort, template.FrontendPort);

            Text = "Finance Core Launcher";
            StartPosition = FormStartPosition.CenterScreen;
            highContrast = SystemInformation.HighContrast;
            BackColor = highContrast ? SystemColors.Window : Paper;
            ForeColor = highContrast ? SystemColors.WindowText : Ink;
            Font = new Font("Segoe UI", 10, FontStyle.Regular, GraphicsUnit.Point);
            try
            {
                using (var source = new Icon(Path.Combine(projectRoot, "public", "branding", "launcher-icon.ico")))
                    Icon = brandIcon = (Icon)source.Clone();
            }
            catch (Exception) { }
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            MinimumSize = new Size(620, 365);
            ClientSize = new Size(660, 330);

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                Padding = new Padding(20),
                ColumnCount = 3,
                RowCount = 7
            };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 130));
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 115));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 44));
            for (int i = 0; i < 4; i++) layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 44));
            Controls.Add(layout);

            var header = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1 };
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 152));
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            header.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            brandLogo = new PictureBox
            {
                Name = "brandLogo",
                AccessibleName = "FINCR",
                Dock = DockStyle.Fill,
                Margin = new Padding(0, 5, 14, 5),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = highContrast ? Color.White : Paper,
                Image = LoadLogo(projectRoot)
            };
            var title = new Label
            {
                Text = "Finance Core Launcher",
                Dock = DockStyle.Fill,
                TextAlign = ContentAlignment.MiddleLeft,
                Font = new Font(Font.FontFamily, 13, FontStyle.Bold)
            };
            header.Controls.Add(brandLogo, 0, 0);
            header.Controls.Add(title, 1, 0);
            layout.Controls.Add(header, 0, 0);
            layout.SetColumnSpan(header, 3);
            credentialStatus = AddStatus(layout, 1, "Credential", "credentialStatus", highContrast);
            dataStatus = AddStatus(layout, 2, "Data source", "dataStatus", highContrast);
            backendStatus = AddStatus(layout, 3, "Backend", "backendStatus", highContrast);
            frontendStatus = AddStatus(layout, 4, "Frontend", "frontendStatus", highContrast);

            credentialButton = new Button { Text = "Credential...", Dock = DockStyle.Fill, Name = "credentialButton" };
            StyleButton(credentialButton, false, highContrast);
            layout.Controls.Add(credentialButton, 2, 1);
            messageStatus = new Label { Name = "messageStatus", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
            layout.Controls.Add(messageStatus, 0, 5);
            layout.SetColumnSpan(messageStatus, 3);

            var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false, FlowDirection = FlowDirection.LeftToRight };
            startButton = AddButton(actions, "Start", "startButton", 90);
            stopButton = AddButton(actions, "Stop", "stopButton", 90);
            refreshButton = AddButton(actions, "Refresh Status", "refreshButton", 125);
            openButton = AddButton(actions, "Open Finance Core", "openButton", 155);
            StyleButton(startButton, true, highContrast);
            StyleButton(stopButton, false, highContrast);
            StyleButton(refreshButton, false, highContrast);
            StyleButton(openButton, false, highContrast);
            layout.Controls.Add(actions, 0, 6);
            layout.SetColumnSpan(actions, 3);
            startButton.Click += StartClicked;
            stopButton.Click += StopClicked;
            credentialButton.Click += CredentialClicked;
            openButton.Click += OpenClicked;
            refreshButton.Click += delegate { stateGeneration++; messageStatus.Text = ""; RefreshView(); };
            FormClosing += ClosingRequested;
            statusTimer = new Timer { Interval = 1500 };
            statusTimer.Tick += RefreshTick;
            Shown += delegate { statusTimer.Start(); };
            FormClosed += delegate { statusTimer.Stop(); statusTimer.Dispose(); controller.Dispose(); if (brandLogo.Image != null) brandLogo.Image.Dispose(); if (brandIcon != null) brandIcon.Dispose(); };
            RefreshView();
        }

        private async void StopClicked(object sender, EventArgs e)
        {
            if (!busy && prompts.ConfirmStop(this)) await StopManaged(false);
        }

        private async void ClosingRequested(object sender, FormClosingEventArgs e)
        {
            if (allowClose) return;
            if (busy)
            {
                e.Cancel = true;
                messageStatus.Text = "Wait for the current operation to finish.";
                return;
            }
            if (!controller.Status().CanStop) return;
            e.Cancel = true;
            if (prompts.ConfirmStop(this)) await StopManaged(true);
        }

        private async Task StopManaged(bool closeAfterStop)
        {
            try
            {
                busy = true;
                observedReady = false;
                stateGeneration++;
                RefreshView();
                messageStatus.Text = "Stopping services...";
                string result = await Task.Run(() => controller.Stop(stopTimeoutMilliseconds));
                while (result != "STOPPED")
                {
                    RefreshView();
                    messageStatus.Text = "Some services have not stopped.";
                    StopChoice choice = prompts.ChooseStopTimeout(this);
                    if (choice == StopChoice.Cancel) break;
                    if (choice == StopChoice.Force)
                    {
                        if (!prompts.ConfirmForceStop(this)) continue;
                        result = await Task.Run(() => controller.ForceStop(5000));
                    }
                    else if (choice == StopChoice.Retry)
                        result = await Task.Run(() => controller.Stop(stopTimeoutMilliseconds));
                    else result = await Task.Run(() => controller.WaitForStop(stopTimeoutMilliseconds));
                }
                if (result == "STOPPED")
                {
                    messageStatus.Text = "Services stopped.";
                    if (closeAfterStop) allowClose = true;
                }
                else messageStatus.Text = "Services have not stopped. Retry or force stop after confirming.";
            }
            catch (Exception) { messageStatus.Text = "The services could not be stopped."; }
            finally
            {
                busy = false;
                if (!IsDisposed) RefreshView();
            }
            if (allowClose && !IsDisposed) Close();
        }

        private static Label AddStatus(TableLayoutPanel layout, int row, string title, string name, bool highContrast)
        {
            layout.Controls.Add(new Label
            {
                Text = title,
                Dock = DockStyle.Fill,
                TextAlign = ContentAlignment.MiddleLeft,
                ForeColor = highContrast ? SystemColors.WindowText : Muted
            }, 0, row);
            var value = new Label { Name = name, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true };
            layout.Controls.Add(value, 1, row);
            return value;
        }

        protected override void WndProc(ref Message message)
        {
            if (ActivationMessage != 0 && message.Msg == unchecked((int)ActivationMessage))
            {
                if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
                Show();
                Activate();
                return;
            }
            base.WndProc(ref message);
        }

        private static Image LoadLogo(string root)
        {
            try
            {
                using (var source = Image.FromFile(Path.Combine(root, "public", "branding", "launcher-logo.png")))
                    return new Bitmap(source);
            }
            catch (Exception) { return null; }
        }

        private static void StyleButton(Button button, bool primary, bool highContrast)
        {
            if (highContrast) return;
            button.FlatStyle = FlatStyle.Flat;
            button.UseVisualStyleBackColor = false;
            button.BackColor = primary ? Accent : Color.White;
            button.ForeColor = primary ? Color.White : Ink;
            button.FlatAppearance.BorderColor = primary ? Accent : Line;
            button.FlatAppearance.MouseOverBackColor = primary ? ColorTranslator.FromHtml("#31546A") : ColorTranslator.FromHtml("#EEF3F7");
        }

        private static Button AddButton(FlowLayoutPanel parent, string text, string name, int width)
        {
            var button = new Button { Text = text, Name = name, Width = width, Height = 30, Margin = new Padding(0, 3, 8, 3) };
            parent.Controls.Add(button);
            return button;
        }

        private void RefreshView()
        {
            RefreshConfiguration();
            ApplyStatus(controller.Status());
        }

        private void RefreshConfiguration()
        {
            var credential = Configuration.CheckCredentials(host.ProcessValue("FINANCE_CORE_ADMIN_TOKEN"),
                host.UserValue("FINANCE_CORE_ADMIN_TOKEN"));
            credentialStatus.Text = !String.IsNullOrEmpty(temporaryCredential) ? "Configured (temporary)" :
                credential.Code == "INPUT_REQUIRED" ? "Not configured" :
                credential.Code == "NEEDS_SELECTION" ? "Selection required" : "Configured (" + credential.DefaultSource + ")";
            var root = Configuration.CheckDataRoot(host.ProcessValue("FINANCE_CORE_DATA_ROOT"),
                host.UserValue("FINANCE_CORE_DATA_ROOT"), projectRoot);
            dataStatus.Text = root.Code == "DATA_ROOT_CONFLICT" ? "Configuration conflict" :
                root.Code == "DATA_ROOT_INVALID" ? "Invalid configuration" :
                root.Source + (root.Code == "READY" ? " (existing Registry)" : " (Registry missing)");
        }

        private void ApplyStatus(LauncherStatus status)
        {
            backendStatus.Text = status.Backend;
            frontendStatus.Text = status.Frontend;
            startButton.Enabled = !busy && status.CanStart;
            stopButton.Enabled = !busy && status.CanStop;
            openButton.Enabled = !busy && status.CanOpen;
            refreshButton.Enabled = !busy;
            credentialButton.Enabled = !busy;
            if (!busy && observedReady && !status.CanOpen)
            {
                bool backendReady = status.Backend == "Ready (managed)";
                bool frontendReady = status.Frontend == "Ready (managed)";
                messageStatus.Text = !backendReady && frontendReady ? "Backend unavailable. The frontend remains running." :
                    backendReady && !frontendReady ? "Frontend unavailable. The backend remains running." :
                    "The managed services are unavailable.";
                observedReady = false;
            }
            if (!busy && status.CanOpen) observedReady = true;
        }

        private async void RefreshTick(object sender, EventArgs e)
        {
            if (busy || refreshing || IsDisposed) return;
            refreshing = true;
            int generation = stateGeneration;
            try
            {
                LauncherStatus status = await Task.Run(() => controller.Status());
                if (!IsDisposed && !busy && generation == stateGeneration)
                {
                    RefreshConfiguration();
                    ApplyStatus(status);
                }
            }
            catch (Exception) { if (!IsDisposed) messageStatus.Text = "Service status could not be checked."; }
            finally { refreshing = false; }
        }

        private async void StartClicked(object sender, EventArgs e)
        {
            if (busy) return;
            try
            {
                var root = Configuration.CheckDataRoot(host.ProcessValue("FINANCE_CORE_DATA_ROOT"),
                    host.UserValue("FINANCE_CORE_DATA_ROOT"), projectRoot);
                if (root.Code != "READY") { messageStatus.Text = DataRootMessage(root.Code); return; }
                if (!Configuration.CheckProxy(host.ProcessValue("FC_UI_API_TARGET"), host.UserValue("FC_UI_API_TARGET")))
                {
                    messageStatus.Text = "The configured API target is not the local FC backend.";
                    return;
                }
                string processCredential = host.ProcessValue("FINANCE_CORE_ADMIN_TOKEN");
                string userCredential = host.UserValue("FINANCE_CORE_ADMIN_TOKEN");
                var credential = Configuration.CheckCredentials(processCredential, userCredential);
                string selected = temporaryCredential;
                CredentialSource selectedSource = CredentialSource.Input;
                if (String.IsNullOrEmpty(selected) && credential.Code == "NEEDS_SELECTION")
                {
                    CredentialSource source = prompts.ChooseCredentialSource(this);
                    selectedSource = source;
                    selected = source == CredentialSource.User ? userCredential :
                        source == CredentialSource.Process ? processCredential :
                        source == CredentialSource.Input ? RequestCredential() : null;
                }
                else if (String.IsNullOrEmpty(selected) && credential.Code == "INPUT_REQUIRED") selected = RequestCredential();
                else if (String.IsNullOrEmpty(selected))
                {
                    selectedSource = credential.DefaultSource == "User" ? CredentialSource.User : CredentialSource.Process;
                    selected = selectedSource == CredentialSource.User ? userCredential : processCredential;
                }
                if (String.IsNullOrEmpty(selected)) return;
                var currentRoot = Configuration.CheckDataRoot(host.ProcessValue("FINANCE_CORE_DATA_ROOT"),
                    host.UserValue("FINANCE_CORE_DATA_ROOT"), projectRoot);
                if (currentRoot.Code != "READY" || !String.Equals(root.Root, currentRoot.Root, StringComparison.OrdinalIgnoreCase) ||
                    !Configuration.CheckProxy(host.ProcessValue("FC_UI_API_TARGET"), host.UserValue("FC_UI_API_TARGET")) ||
                    (selectedSource == CredentialSource.User && !String.Equals(userCredential, host.UserValue("FINANCE_CORE_ADMIN_TOKEN"), StringComparison.Ordinal)) ||
                    (selectedSource == CredentialSource.Process && !String.Equals(processCredential, host.ProcessValue("FINANCE_CORE_ADMIN_TOKEN"), StringComparison.Ordinal)))
                {
                    messageStatus.Text = "Configuration changed. Review it before starting.";
                    return;
                }
                LaunchSpecification specification = CreateSpecification(root.Root, selected);
                if (specification == null)
                {
                    messageStatus.Text = "Required FC dependencies are not available.";
                    return;
                }
                busy = true;
                stateGeneration++;
                RefreshView();
                backendStatus.Text = "Starting";
                frontendStatus.Text = "Starting";
                messageStatus.Text = "Starting services...";
                string result = await Task.Run(() => controller.Start(specification, 20000));
                if (result == "READY")
                {
                    messageStatus.Text = "Services are ready.";
                    if (controller.Status().CanOpen)
                    {
                        try { host.OpenUrl("http://127.0.0.1:" + specification.FrontendPort + "/"); }
                        catch (Exception) { messageStatus.Text = "Services are ready, but the browser could not be opened."; }
                    }
                }
                else if (result == "PORT_IN_USE")
                    messageStatus.Text = PortConflictMessage();
                else messageStatus.Text = ErrorMessage(result);
            }
            catch (Exception) { messageStatus.Text = "The launcher could not start the services."; }
            finally { busy = false; RefreshView(); }
        }

        private void CredentialClicked(object sender, EventArgs e)
        {
            if (busy) return;
            if (!String.IsNullOrEmpty(RequestCredential()))
                messageStatus.Text = "Temporary credential set for the next start.";
            RefreshView();
        }

        private void OpenClicked(object sender, EventArgs e)
        {
            if (busy) return;
            try
            {
                if (!controller.Status().CanOpen)
                {
                    messageStatus.Text = "The managed services are not ready.";
                    RefreshView();
                    return;
                }
                int port = template == null ? 5174 : template.FrontendPort;
                host.OpenUrl("http://127.0.0.1:" + port + "/");
            }
            catch (Exception) { messageStatus.Text = "The browser could not be opened."; }
        }

        private string RequestCredential()
        {
            CredentialInput input = prompts.RequestCredential(this);
            if (input == null || String.IsNullOrEmpty(input.Value)) return null;
            temporaryCredential = input.Value;
            return input.Value;
        }

        private string PortConflictMessage()
        {
            LauncherStatus status = controller.Status();
            bool backendExternal = status.Backend == "Reachable (not managed)";
            bool frontendExternal = status.Frontend == "Reachable (not managed)";
            if (backendExternal && frontendExternal)
                return "Finance Core is already running outside this launcher. Use Open Finance Core, or stop it before starting here.";
            if (frontendExternal)
                return "The frontend is already running outside this launcher, but the backend is not healthy on port 8788. Stop that frontend or restart both services here.";
            if (backendExternal)
                return "The backend is already running outside this launcher, but the frontend is not healthy on port 5174. Stop that backend or restart both services here.";
            return "A required port is in use by another service. Stop it before starting Finance Core here.";
        }

        private LaunchSpecification CreateSpecification(string dataRoot, string credential)
        {
            var source = template;
            if (source == null)
            {
                string python = Path.Combine(projectRoot, "backend", ".venv", "Scripts", "python.exe");
                string vite = Path.Combine(projectRoot, "node_modules", "vite", "bin", "vite.js");
                string node = FindExecutable(host.ProcessValue("PATH"), "node.exe");
                if (!File.Exists(python) || !File.Exists(vite) || node == null) return null;
                source = new LaunchSpecification
                {
                    BackendExecutable = python,
                    BackendArguments = new[] { "-B", "-m", "uvicorn", "finance_core.main:app", "--host", "127.0.0.1", "--port", "8788" },
                    BackendPort = 8788,
                    FrontendExecutable = node,
                    FrontendArguments = new[] { vite, "--host", "127.0.0.1", "--port", "5174", "--strictPort" },
                    FrontendPort = 5174
                };
            }
            var parent = host.ProcessEnvironment();
            var frontendEnvironment = Configuration.ChildEnvironment(parent, false, null, null);
            frontendEnvironment["FC_UI_API_TARGET"] = "http://127.0.0.1:" + source.BackendPort;
            return new LaunchSpecification
            {
                ProjectRoot = projectRoot,
                DataRoot = dataRoot,
                BackendExecutable = source.BackendExecutable,
                BackendArguments = source.BackendArguments,
                BackendPort = source.BackendPort,
                BackendEnvironment = Configuration.ChildEnvironment(parent, true, credential, dataRoot),
                FrontendExecutable = source.FrontendExecutable,
                FrontendArguments = source.FrontendArguments,
                FrontendPort = source.FrontendPort,
                FrontendEnvironment = frontendEnvironment
            };
        }

        private static string FindExecutable(string path, string name)
        {
            if (String.IsNullOrEmpty(path)) return null;
            foreach (string part in path.Split(';'))
            {
                try
                {
                    string directory = Environment.ExpandEnvironmentVariables(part.Trim().Trim('"'));
                    if (directory.Length == 0) continue;
                    string candidate = Path.Combine(directory, name);
                    if (File.Exists(candidate)) return candidate;
                }
                catch (Exception) { }
            }
            return null;
        }

        private static string DataRootMessage(string code)
        {
            if (code == "DATA_ROOT_CONFLICT") return "Data source settings conflict. Resolve them before starting.";
            if (code == "DATA_ROOT_INVALID") return "The configured data source is invalid.";
            return "No existing Registry was found. Check the data source configuration.";
        }

        private static string ErrorMessage(string code)
        {
            if (code.EndsWith("_CLEANUP_INCOMPLETE", StringComparison.Ordinal))
                return "Startup failed and some managed services are still running. Stop them before retrying.";
            if (code == "PORT_IN_USE") return "A required port is in use by another service.";
            if (code == "REGISTRY_MISSING") return "No existing Registry was found. Check the data source configuration.";
            if (code.StartsWith("BACKEND_", StringComparison.Ordinal)) return "The backend did not start or become ready.";
            if (code.StartsWith("FRONTEND_", StringComparison.Ordinal)) return "The frontend did not start or become ready.";
            return "The services could not be started.";
        }
    }
}
