using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;

[assembly: AssemblyTitle("PrivacyGuard Setup")]
[assembly: AssemblyProduct("PrivacyGuard")]

internal static class Setup
{
    private const string VerifySignature = @"
        $ErrorActionPreference = 'Stop'
        $signature = Get-AuthenticodeSignature -LiteralPath $env:PRIVACYGUARD_SETUP_FILE
        if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate -or
            $signature.SignerCertificate.Thumbprint -ne $env:PRIVACYGUARD_SETUP_SIGNER -or
            $signature.SignerCertificate.Subject -eq $signature.SignerCertificate.Issuer) { exit 1 }
    ";

    private static int Main(string[] args)
    {
        Console.OutputEncoding = Encoding.UTF8;
        bool verifyOnly = args.Length == 1 && args[0] == "--verify";
        bool offline = args.Length == 2 && args[0] == "--offline";
        if (args.Length != 0 && !verifyOnly && !offline) return 2;

        Assembly assembly = typeof(Setup).Assembly;
        string signer;
        using (StreamReader identity = new StreamReader(assembly.GetManifestResourceStream("PrivacyGuard.Publisher")))
        {
            signer = identity.ReadToEnd();
        }
        if (RunPowerShell(VerifySignature, assembly.Location, signer, null) != 0)
        {
            Console.Error.WriteLine("Подпись установщика PrivacyGuard не прошла проверку Windows.");
            return 1;
        }
        if (verifyOnly) return 0;

        string staging = Path.Combine(Path.GetTempPath(), "PrivacyGuardSetup-" + Guid.NewGuid().ToString("N"));
        try
        {
            DirectorySecurity security = new DirectorySecurity();
            security.SetAccessRuleProtection(true, false);
            using (WindowsIdentity user = WindowsIdentity.GetCurrent())
            {
                security.AddAccessRule(new FileSystemAccessRule(user.User, FileSystemRights.FullControl,
                    InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                    PropagationFlags.None, AccessControlType.Allow));
            }
            Directory.CreateDirectory(staging, security);
            using (Stream payload = assembly.GetManifestResourceStream("PrivacyGuard.Payload"))
            using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                string stagingFull = Path.GetFullPath(staging) + Path.DirectorySeparatorChar;
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    string destination = Path.GetFullPath(Path.Combine(staging, entry.FullName));
                    if (!destination.StartsWith(stagingFull, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidDataException("Archive entry escapes staging directory.");
                    }
                    if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(destination);
                    }
                    else
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(destination));
                        entry.ExtractToFile(destination, true);
                    }
                }
            }
            const string install = @"
                $ErrorActionPreference = 'Stop'
                $helper = Join-Path (Split-Path -Parent $env:PRIVACYGUARD_SETUP_FILE) 'lifecycle.ps1'
                foreach ($script in @($env:PRIVACYGUARD_SETUP_FILE, $helper)) {
                    $signature = Get-AuthenticodeSignature -LiteralPath $script
                    if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate -or
                        $signature.SignerCertificate.Thumbprint -ne $env:PRIVACYGUARD_SETUP_SIGNER -or
                        $signature.SignerCertificate.Subject -eq $signature.SignerCertificate.Issuer) { exit 1 }
                }
                if (-not (Get-ExecutionPolicy -List | Where-Object ExecutionPolicy -ne Undefined)) {
                    Set-ExecutionPolicy -Scope Process AllSigned -Force
                }
                if ($env:PRIVACYGUARD_SETUP_WHEELS) {
                    & $env:PRIVACYGUARD_SETUP_FILE -WheelDir $env:PRIVACYGUARD_SETUP_WHEELS
                } else {
                    & $env:PRIVACYGUARD_SETUP_FILE
                }
                exit $LASTEXITCODE
            ";
            return RunPowerShell(install, Path.Combine(staging, "installer", "install.ps1"), signer,
                offline ? Path.GetFullPath(args[1]) : null);
        }
        catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is InvalidDataException)
        {
            Console.Error.WriteLine("Не удалось распаковать установщик PrivacyGuard. Скачайте файл заново.");
            return 1;
        }
        finally
        {
            if (Directory.Exists(staging)) Directory.Delete(staging, true);
        }
    }

    private static int RunPowerShell(string command, string path, string signer, string wheels)
    {
        string powershell = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
        string encoded = Convert.ToBase64String(Encoding.Unicode.GetBytes(command));
        ProcessStartInfo start = new ProcessStartInfo(powershell, "-NoProfile -EncodedCommand " + encoded);
        start.UseShellExecute = false;
        start.EnvironmentVariables.Remove("PSModulePath");
        start.EnvironmentVariables["PRIVACYGUARD_SETUP_FILE"] = path;
        start.EnvironmentVariables["PRIVACYGUARD_SETUP_SIGNER"] = signer;
        start.EnvironmentVariables["PRIVACYGUARD_SETUP_WHEELS"] = wheels ?? "";
        using (Process process = Process.Start(start))
        {
            process.WaitForExit();
            return process.ExitCode;
        }
    }
}
