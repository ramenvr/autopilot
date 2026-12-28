// Where the brain is, and starting it: the agent service (`autopilot serve`) the panel starts when none runs, and an
// editor that Autopilot itself started for a run (autopilot/engines/sbox.py's launch_command).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

/// <summary>-Playtest... on this editor's command line, as the other plugins take them.</summary>
public static class Launched
{
	static readonly string[] args = Environment.GetCommandLineArgs();
	public static string Arg( string name ) => args.FirstOrDefault( a => a.StartsWith( $"-{name}=", StringComparison.OrdinalIgnoreCase ) )?[(name.Length + 2)..].Trim( '"' ) ?? "";
	static bool Flag( string name ) => args.Any( a => a.Equals( "-" + name, StringComparison.OrdinalIgnoreCase ) );

	public static readonly string Url = Arg( "PlaytestUrl" );
	public static bool Here => Url != "";
	static readonly bool stays = Flag( "PlaytestStayOpen" ), hidden = Flag( "PlaytestHidden" );
	static bool ready, ending;
	static RealTimeSince alone;
	static StreamWriter log;

	/// <summary>The run asked for, for the hello.</summary>
	public static JsonObject Run => Arg( "Playtest" ) is { Length: > 0 } kind ? new JsonObject { ["kind"] = kind.ToLowerInvariant(), ["goal"] = Arg( "PlaytestGoal" ) } : null;

	/// <summary>Whether the editor is up, so it can be connected (its scene is open, or the one asked for).</summary>
	public static bool Ready()
	{
		if ( ready ) return true;
		if ( EditorWindow is null || !EditorWindow.IsValid || SceneEditorSession.Active is null ) return false;
		if ( hidden ) EditorWindow.MakeMinimized();
		if ( Arg( "PlaytestMap" ) is { Length: > 0 } map )
			try { Ops.OpenScene( map ); } catch ( OpError e ) { Log.Warning( $"[Autopilot] {e.Message}" ); }
		(ready, alone) = (true, 0);
		return true;
	}

	/// <summary>An editor nobody opened mustn't stay behind: it goes when its brain does.</summary>
	public static void Tick()
	{
		if ( !Here || !ready ) return;
		if ( AutopilotSbox.Run.Welcomed ) alone = 0;
		if ( alone > 60 ) Quit();
	}

	public static void Finished() { if ( Here && !stays ) Quit(); }

	static void Quit()
	{
		if ( ending ) return;
		ending = true;
		if ( Game.IsPlaying ) EditorScene.Stop();
		EditorUtility.Quit();
	}

	/// <summary>The game's log, for the file Autopilot names (it tells the person where to look).</summary>
	public static void Write( string line )
	{
		if ( Arg( "PlaytestLog" ) is not { Length: > 0 } path ) return;
		try
		{
			log ??= new StreamWriter( new FileStream( path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite ) ) { AutoFlush = true };
			log.WriteLine( line );
		}
		catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException ) { }
	}
}

public static class Service
{
	const string Default = "ws://127.0.0.1:8765/v1/bridge";
	public enum State { Idle, Starting, Failed, NotFound, Installing, NotInstalled }

	public static State Now;
	public static string LogPath = "";
	static int pid;
	static RealTimeSince since, looked = 100;
	static string found;

	static string Kept( string name ) => Path.Combine( Project.Current.GetRootPath(), ".sbox", name );

	/// <summary>Autopilot's own folder for this user (autopilot/bridge.py's brain_file).</summary>
	public static string Folder => Path.Combine( OperatingSystem.IsWindows() ? Environment.GetFolderPath( Environment.SpecialFolder.LocalApplicationData )
		: Environment.GetEnvironmentVariable( "XDG_CONFIG_HOME" ) is { Length: > 0 } x ? x : Path.Combine( Environment.GetFolderPath( Environment.SpecialFolder.UserProfile ), ".config" ), "Autopilot" );

	public static JsonObject ReadJson( string path )
	{
		try { return File.Exists( path ) ? JsonNode.Parse( File.ReadAllText( path ) ) as JsonObject : null; }
		catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException or JsonException ) { return null; }
	}

	static bool Alive( int id )
	{
		try { using var p = Process.GetProcessById( id ); return !p.HasExited; }
		catch ( Exception ) { return false; }
	}

	/// <summary>A port of the person's own (.sbox/autopilot_port): they run the service themselves.</summary>
	public static bool OwnPort => File.Exists( Kept( "autopilot_port" ) );

	/// <summary>The brain's address: the command line's, the project's own port, a running service's, else the default.</summary>
	public static string Url()
	{
		if ( Launched.Here ) return Launched.Url;
		try { if ( OwnPort && int.TryParse( File.ReadAllText( Kept( "autopilot_port" ) ).Trim(), out var port ) ) return $"ws://127.0.0.1:{port}/v1/bridge"; }
		catch ( IOException ) { }
		return Announced() ?? Default;
	}

	static string Announced()
	{
		if ( looked < 1 ) return found;
		looked = 0;
		var brain = ReadJson( Path.Combine( Folder, "brain.json" ) );
		found = null;
		try { if ( brain is not null && Alive( (int)brain["pid"] ) && (string)brain["url"] is { } url && url.StartsWith( "ws://127.0.0.1:" ) ) found = url; }
		catch ( Exception e ) when ( e is InvalidOperationException or FormatException or ArgumentException or NullReferenceException ) { }
		return found;
	}

	/// <summary>The `autopilot` command: what the installer noted for this project, on PATH, or the downloads' place.</summary>
	static string Command()
	{
		if ( ReadJson( Kept( "autopilot.json" ) )?["command"] is JsonValue v && v.TryGetValue<string>( out var noted ) && File.Exists( noted ) ) return noted;
		var name = OperatingSystem.IsWindows() ? "autopilot.exe" : "autopilot";
		return (Environment.GetEnvironmentVariable( "PATH" ) ?? "").Split( Path.PathSeparator ).Append( Path.Combine( Environment.GetFolderPath( Environment.SpecialFolder.UserProfile ), ".local", "bin" ) )
			.Where( d => d.Trim() != "" ).Select( d => Path.Combine( d.Trim().Trim( '"' ), name ) ).FirstOrDefault( File.Exists );
	}

	const string Stamp = "agent-service.json";

	/// <summary>The agent service's installer, which a download of the plugin carries (package.py); null in one from a checkout.</summary>
	static string Installer()
	{
		var folder = Path.Combine( Project.Current.GetRootPath(), "Editor", "Autopilot", "agent_service" );
		var script = Path.Combine( folder, OperatingSystem.IsWindows() ? "install.ps1" : "install.sh" );
		return File.Exists( script ) && File.Exists( Path.Combine( folder, Stamp ) ) ? script : null;
	}

	/// <summary>Whether this download's agent service isn't the one installed (the installer leaves its stamp).</summary>
	public static bool CanInstall => Installer() is { } script && !Launched.Here && !OwnPort
		&& ReadJson( Path.Combine( Path.GetDirectoryName( script ), Stamp ) )?.ToJsonString() != ReadJson( Path.Combine( Folder, Stamp ) )?.ToJsonString();
	public static bool Installed => Command() is not null;

	/// <summary>Installs it for this user, as the person asked; then starts it.</summary>
	public static void Install()
	{
		if ( Now is State.Installing or State.Starting || Run.Active || Installer() is not { } script ) return;
		Launch( OperatingSystem.IsWindows() ? "powershell.exe" : "sh", OperatingSystem.IsWindows() ? "-NoProfile -ExecutionPolicy Bypass -File" : "", script, State.Installing, State.NotInstalled, "install" );
	}

	/// <summary>Runs a program with no window, through the shell, so that its output goes to a log and not to a pipe that a
	/// code reload would leave unread.</summary>
	static void Launch( string exe, string before, string file, State now, State failed, string logName, string after = "" )
	{
		Run.Version++;
		var logs = Path.Combine( Folder, "logs" );
		LogPath = Path.Combine( logs, $"{logName}-{DateTime.Now:yyyyMMdd-HHmmss}.log" );
		var words = file == "" ? after : $"{before} \"{file}\" {after}";
		var info = OperatingSystem.IsWindows() ? new ProcessStartInfo( "cmd.exe", $"/d /s /c \"\"{exe}\" {words} >> \"{LogPath}\" 2>&1\"" )
			: new ProcessStartInfo( "/bin/sh", new[] { "-c", "exec \"$0\" " + words + " >> \"$1\" 2>&1", exe, LogPath } );
		(info.UseShellExecute, info.CreateNoWindow, info.WorkingDirectory) = (false, true, Path.IsPathRooted( exe ) ? Path.GetDirectoryName( exe ) : Folder);
		try
		{
			Directory.CreateDirectory( logs );
			using var p = Process.Start( info );
			(pid, since, Now) = (p.Id, 0, now);
		}
		catch ( Exception e )
		{
			Now = failed;
			Log.Warning( $"[Autopilot] {exe} couldn't be started: {e.Message}" );
		}
	}

	/// <summary>Starts the service with no window, its output in a log; it ends with this editor.</summary>
	public static void Start()
	{
		if ( Now is State.Starting or State.Installing || Run.Welcomed ) return;
		Run.Version++;
		var exe = Command();
		if ( exe is null ) { Now = State.NotFound; return; }
		Launch( exe, "", "", State.Starting, State.Failed, "agent-service", $"serve --port 0 --exit-with {Environment.ProcessId}" );
	}

	/// <summary>Once the panel shows: a service of its own, unless one runs or the person runs theirs.</summary>
	public static void Wanted()
	{
		if ( Now == State.Idle && !Launched.Here && !OwnPort && Announced() is null ) Start();
	}

	public static void Tick()
	{
		if ( Now == State.Installing )
		{
			if ( since < 1 || Alive( pid ) ) return;
			Now = CanInstall ? State.NotInstalled : State.Idle;  // (the installer leaves its stamp once the service is in)
			if ( Now == State.Idle ) Start();
			Run.Version++;
		}
		if ( Now != State.Starting ) return;
		if ( Run.Welcomed ) Now = State.Idle;
		else if ( since > 1 && !Alive( pid ) || since > 60 ) Now = State.Failed;
		else return;
		Run.Version++;
	}
}
