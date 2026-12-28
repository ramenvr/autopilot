// The run going, as the brain tells it (its frames besides requests), and what the panel asks of the brain.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;

namespace AutopilotSbox;

public static class Run
{
	public static bool Active, Welcomed, CanSteer, CanRedirect, CanAccount, CanDetect, CanInstruct, DetectorsOn = true;
	public static string Status = "", Problem = "", Summary = "", ReportDir = "", Recording = "", NoRecording = "", Account = "", SignInUrl = "", Stage = "", Doing = "", Used = "";
	public static bool NeedsSignIn, NeedsSetup;
	public static string Session = "";  // (the brain's name for this connection: asked for again after a drop, the run goes on)
	/// <summary>The brain's last account frame: how runs are paid for, the keys (masked), the models that can be picked.</summary>
	public static JsonObject AccountFrame;
	static string prompt = "", kind = "";
	static RealTimeSince sinceStart;
	static double? billed;
	/// <summary>The tokens of the run shown, a model each, as the brain's usage frame lists them.</summary>
	public static JsonArray UsedBy;
	/// <summary>The project's instructions for Autopilot, as the brain's file has them; and how often they were read.</summary>
	public static string Instructions = "", InstructionsPath = "", InstructionsProblem = "";
	public static int InstructionsRead;
	public static double Seconds => Active ? sinceStart : 0;
	public static readonly List<(string Kind, string Text)> Feed = new();
	public static int Version;  // (goes up with every change: the panel draws again)

	static string Str( JsonNode m, string k ) => (m as JsonObject)?[k] is JsonValue v && v.TryGetValue<string>( out var s ) ? s : "";
	static bool Bool( JsonNode m, string k ) => (m as JsonObject)?[k] is JsonValue v && v.TryGetValue<bool>( out var b ) && b;

	public static void Say( string text )
	{
		Status = text;
		Version++;
	}

	public static void Disconnected()
	{
		if ( Welcomed && Active ) Say( "The connection dropped: waiting for the agent service" );
		(Welcomed, Forgetting) = (false, false);
		Version++;
	}

	public static void Handle( JsonObject m )
	{
		Version++;
		switch ( Str( m, "type" ) )
		{
			case "welcome":
				var features = (m["features"] as JsonArray)?.Select( f => (string)f ).ToHashSet() ?? new();
				(CanSteer, CanAccount, CanDetect, CanInstruct) = (features.Contains( "steer" ), features.Contains( "account" ), features.Contains( "detectors" ), features.Contains( "instructions" ));
				CanRedirect = features.Contains( "steer_mode" );
				(Welcomed, Problem) = (true, "");
				var session = Str( m, "session" );
				if ( Active && session != Session ) (Active, Problem) = (false, "The agent service ended, and the run with it");
				if ( session != Session ) Body.Forget();
				Session = session;
				if ( Str( m, "role" ) == "cli" && !Active ) Begin( Launched.Run );
				if ( CanInstruct ) AutopilotLink.Send( new JsonObject { ["type"] = "instructions" } );
				if ( CanAccount ) AutopilotLink.Send( new JsonObject { ["type"] = "account" } );
				break;
			case "status": Status = Str( m, "text" ); break;
			case "usage":
				var models = (m["models"] as JsonArray)?.OfType<JsonObject>().ToArray() ?? Array.Empty<JsonObject>();
				double Sum( string k ) => models.Sum( x => Ops.Num( x, k, 0 ) );
				Used = $"{Sum( "input" ) + Sum( "cache_read" ) + Sum( "cache_write" ):N0} tokens in, {Sum( "output" ):N0} out";
				UsedBy = (JsonArray)m["models"]?.DeepClone();
				break;
			case "jev": Decisions.Add( m ); break;
			case "instructions":
				(Instructions, InstructionsPath) = (Str( m, "text" ), Str( m, "path" ));
				InstructionsProblem = Bool( m, "ok" ) ? "" : Str( m, "message" );
				InstructionsRead++;
				break;
			case "bill": billed = Ops.Num( m, "usd", 0 ); break;
			case "setup_saved" or "preferences_saved": Status = Bool( m, "ok" ) ? "Saved" : "Not saved: " + Str( m, "message" ); break;
			case "activity":
				if ( Str( m, "stage" ) is { Length: > 0 } stage ) Stage = stage;
				Doing = Str( m, "text" );
				Add( Str( m, "kind" ), Doing );
				break;
			case "finding": Found( m["finding"] as JsonObject ); break;
			case "run_started": Begin( m["run"] as JsonObject ); break;
			case "memory_state":
				DetectorsOn = m["detectors"] is null || Bool( m, "detectors" );
				var runs = (int)Ops.Num( m, "runs", 0 );
				Memory = runs == 0 && !Bool( m, "notes" ) && !Bool( m, "lib" ) ? "empty" : $"{runs} run{(runs == 1 ? "" : "s")}";
				break;
			case "memory_cleared": (Forgetting, Forgot) = (false, Bool( m, "ok" ) ? "Memory reset" : $"Memory not reset: {Str( m, "message" )}"); break;
			case "error": (Problem, Active) = (Str( m, "message" ), false); break;
			case "account":
				var mode = Str( m, "mode" );
				var signedIn = Bool( m, "signed_in" );
				AccountFrame = m;
				(NeedsSetup, NeedsSignIn) = (mode == "none", mode == "aura" && !signedIn);
				var who = Str( m, "email" ) is { Length: > 0 } email ? email : "the Aura app's account";
				Account = mode == "own_keys" ? "Runs use your own keys" : mode == "aura" ? signedIn ? $"Runs use Aura, signed in as {who}" : "Not signed in to Aura"
					: signedIn ? $"Signed in to Aura as {who}: press Use Aura in Setup to run on it" : "Not set up yet";
				if ( m["out_of_credits"] is JsonObject none ) Account += "\n" + Str( none, "message" );
				if ( signedIn ) SignInUrl = "";
				break;
			case "aura_sign_in":
				if ( Str( m, "state" ) == "waiting" ) SignInUrl = Str( m, "url" );
				else if ( Str( m, "state" ) == "error" ) (SignInUrl, Status) = ("", "Sign-in didn't work: " + Str( m, "message" ));
				break;
			case "result": Finish( m ); break;
		}
	}

	/// <summary>What the engine's detectors found in the run shown, one a kind (its signature), and how often.</summary>
	public class Finding { public string Signature, Detector, Severity, Summary; public int Count; public bool NotABug; }
	public static List<Finding> Findings = new();

	static void Found( JsonObject f )
	{
		if ( f is null ) return;
		var signature = Str( f, "signature" );
		var count = Math.Max( 1, (int)Ops.Num( f, "count", 1 ) );
		if ( signature != "" && Findings.Find( x => x.Signature == signature ) is { } known ) { known.Count = Math.Max( known.Count, count ); return; }
		Findings.Add( new Finding { Signature = signature, Detector = Str( f, "detector" ), Severity = Str( f, "severity" ), Summary = Str( f, "summary" ), Count = count } );
		Add( "finding", Str( f, "summary" ) );
	}

	/// <summary>Tells the brain, which mutes that finding in this project from now on (its detectors.json).</summary>
	public static void NotABug( string signature )
	{
		if ( signature == "" || !Welcomed || Findings.Find( x => x.Signature == signature ) is not { NotABug: false } f ) return;
		AutopilotLink.Send( new JsonObject { ["type"] = "feedback", ["signature"] = signature, ["verdict"] = "not_a_bug" } );
		f.NotABug = true;
		if ( ReportDir != "" && Service.ReadJson( Path.Combine( ReportDir, "run.json" ) ) is { } about )
			try { about["findings"] = FindingsJson(); File.WriteAllText( Path.Combine( ReportDir, "run.json" ), about.ToJsonString( new JsonSerializerOptions { WriteIndented = true } ) ); }
			catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException ) { Status = $"It isn't kept in the report: {e.Message}"; }
		Version++;
	}

	static JsonArray FindingsJson() => new( Findings.Select( f => (JsonNode)new JsonObject
	{
		["signature"] = f.Signature, ["detector"] = f.Detector, ["severity"] = f.Severity, ["summary"] = f.Summary, ["count"] = f.Count, ["not_a_bug"] = f.NotABug,
	} ).ToArray() );

	/// <summary>What the brain remembers of this game ("" when it never said), whether it is being reset, and how that went.</summary>
	public static string Memory = "", Forgot = "";
	public static bool Forgetting;

	public static void Forget()
	{
		if ( Active || !Welcomed || Forgetting ) return;
		(Forgetting, Forgot) = (true, "");
		AutopilotLink.Send( new JsonObject { ["type"] = "clear_memory" } );
		Version++;
	}

	static void Add( string kind, string text )
	{
		if ( text == "" ) return;
		Feed.Add( (kind, text) );
		if ( Feed.Count > 200 ) Feed.RemoveAt( 0 );
	}

	static void Begin( JsonObject run )
	{
		Body.Forget();  // (each run says itself what its player is, where it must)
		Feed.Clear();
		Findings.Clear();
		Decisions.Clear();
		UsedBy = null;
		(Active, Summary, ReportDir, Problem, Stage, Doing, Used) = (true, "", "", "", "", "", "");
		(Recording, NoRecording, Points) = ("", "", new());
		(sinceStart, billed) = (0, null);
		kind = Str( run, "kind" );
		prompt = kind == "explore" ? "Explore" : new[] { "prompt", "claim", "goal", "brief" }.Select( k => Str( run, k ) ).FirstOrDefault( t => t != "" ) ?? kind;
	}

	static string Reports => Path.Combine( Project.Current.GetRootPath(), ".sbox", "autopilot" );

	/// <summary>A result in words: a claim's verdict and summary; a goal's or an exploration's notes.</summary>
	static string Told( JsonObject result )
	{
		var said = Str( result, "verdict" ) is { Length: > 0 } v ? v : Str( result, "outcome" );
		if ( said == "" && Str( result, "kind" ) == "goal" ) said = Bool( result, "tested" ) ? "GAME TESTED" : Str( result, "goal" ).StartsWith( "Explore the game for bugs" ) ? "EXPLORED" : Bool( result, "reached" ) ? "GOAL HIT" : "GOAL MISSED";
		return $"{said}\n{Lines( result, "reason" ).Concat( Lines( result, "notes" ) ).FirstOrDefault()}".Trim();
	}

	static IEnumerable<string> Lines( JsonObject result, string key ) => (result[key] is JsonArray all ? all : new JsonArray( result[key]?.DeepClone() )).OfType<JsonValue>().Select( v => v.ToString().Replace( "**", "" ).Trim() ).Where( t => t != "" );

	/// <summary>What the result says besides: an exploration's findings (they start with how much they matter) before what
	/// backs them; a claim's evidence; what went wrong with the run itself.</summary>
	static List<string> PointsOf( JsonObject result ) => Lines( result, "alerts" ).Concat( Lines( result, "notes" ).Skip( Str( result, "reason" ) == "" ? 1 : 0 ).OrderBy( t => t.StartsWith( '[' ) ? 0 : 1 ) ).Concat( Lines( result, "evidence" ) ).ToList();

	/// <summary>The points of the result shown.</summary>
	public static List<string> Points = new();

	static void Finish( JsonObject m )
	{
		var seconds = Seconds;
		Active = false;
		var result = m["result"] as JsonObject ?? new JsonObject();
		(Summary, Points) = (Told( result ), PointsOf( result ));
		var dir = Launched.Arg( "PlaytestReportDir" ) is { Length: > 0 } asked ? Path.GetFullPath( asked ) : Path.Combine( Reports, DateTime.Now.ToString( "yyyyMMdd-HHmmss" ) );
		var pretty = new JsonSerializerOptions { WriteIndented = true };
		try
		{
			Directory.CreateDirectory( dir );
			if ( m["files"] is JsonObject files )
				foreach ( var (key, node) in files )
					if ( Path.GetFileName( key ) is { Length: > 0 } name && node is JsonValue value && value.TryGetValue<string>( out var text ) ) File.WriteAllText( Path.Combine( dir, name ), text );  // (never outside the folder)
			File.WriteAllText( Path.Combine( dir, "result.json" ), result.ToJsonString( pretty ) );
			File.WriteAllText( Path.Combine( dir, "run.json" ), new JsonObject
			{
				["prompt"] = prompt, ["kind"] = kind, ["seconds"] = Math.Round( seconds ), ["used"] = Used, ["billed_usd"] = billed, ["models"] = UsedBy?.DeepClone(), ["findings"] = FindingsJson(),
				["feed"] = new JsonArray( Feed.Select( f => (JsonNode)f.Text ).ToArray() ),
			}.ToJsonString( pretty ) );
			Decisions.Keep( dir );
			ReportDir = dir;
			NoRecording = Str( result, "no_recording" );
			_ = Keep( Str( result["recording"], "video" ), dir );
			Status = $"Run finished in {Clock( seconds )}{(billed is { } usd ? $", {usd:0.00} USD on Aura" : "")}";
		}
		catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException ) { Status = $"Run finished, but the report couldn't be written: {e.Message}"; }
		Launched.Finished();
	}

	/// <summary>The run's video copied into its folder, off the main thread, so it outlives the agent service's own; then
	/// shown. A copy that fails leaves the report without one.</summary>
	static async Task Keep( string video, string dir )
	{
		if ( video == "" ) return;
		var to = Path.Combine( dir, "recording.mp4" );
		try
		{
			await Task.Run( () =>
			{
				File.Copy( video, to + ".part", true );  // (never a cut recording.mp4 to be found)
				File.Move( to + ".part", to, true );
			} );
			if ( ReportDir != dir ) return;
			Recording = to;
		}
		catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException or ArgumentException ) { if ( ReportDir == dir ) NoRecording = $"it couldn't be copied from {video}: {e.Message}"; }
		Version++;
	}

	public static string Clock( double seconds ) => $"{(int)seconds / 60}:{(int)seconds % 60:00}";

	/// <summary>The project's finished runs, the last first: their folders, with what each was asked and found.</summary>
	public static List<(string Folder, string Title, string Told)> History( int most = 20 )
	{
		var runs = new List<(string, string, string)>();
		if ( !Directory.Exists( Reports ) ) return runs;
		foreach ( var dir in Directory.GetDirectories( Reports ).OrderByDescending( d => d, StringComparer.Ordinal ) )
		{
			if ( runs.Count >= most ) break;
			if ( Service.ReadJson( Path.Combine( dir, "result.json" ) ) is not { } result ) continue;
			var about = Service.ReadJson( Path.Combine( dir, "run.json" ) );
			var when = DateTime.TryParseExact( Path.GetFileName( dir ), "yyyyMMdd-HHmmss", null, System.Globalization.DateTimeStyles.None, out var t ) ? t.ToString( "d MMM HH:mm" ) : Path.GetFileName( dir );
			var asked = Str( about, "prompt" ) is { Length: > 0 } p ? p : Str( result, "prompt" );
			runs.Add( (dir, $"{when}  {(asked != "" ? asked : "Run")}", Told( result )) );
		}
		return runs;
	}

	/// <summary>Each model's tokens in words: "opus: 1,000 in (900 of them read again from its cache), 20 out".</summary>
	public static string UsedInWords() => string.Join( "\n", (UsedBy ?? new()).OfType<JsonObject>().Select( m =>
	{
		var cached = Ops.Num( m, "cache_read", 0 );
		return $"{(Str( m, "kind" ) == "llm" ? "" : "Decisions, ")}{Str( m, "model" )}: {Ops.Num( m, "input", 0 ) + cached + Ops.Num( m, "cache_write", 0 ):N0} tokens in{(cached > 0 ? $" ({cached:N0} from its cache)" : "")}, {Ops.Num( m, "output", 0 ):N0} out";
	} ) );

	/// <summary>Forgets the finished run shown, or shows one of the history.</summary>
	public static void Show( string told, string folder )
	{
		if ( Active ) return;
		(Summary, ReportDir, Status, Recording) = (told, folder, "", "");
		var result = folder == "" ? null : Service.ReadJson( Path.Combine( folder, "result.json" ) );
		(NoRecording, Points) = (Str( result, "no_recording" ), result is null ? new() : PointsOf( result ));
		if ( folder != "" && Path.Combine( folder, "recording.mp4" ) is var kept && File.Exists( kept ) ) Recording = kept;
		Feed.Clear();
		Findings.Clear();
		Decisions.Read( folder );
		var about = folder == "" ? null : Service.ReadJson( Path.Combine( folder, "run.json" ) );
		UsedBy = about?["models"]?.DeepClone() as JsonArray;
		foreach ( var f in (about?["findings"] as JsonArray ?? new()).OfType<JsonObject>() )
			Findings.Add( new Finding { Signature = Str( f, "signature" ), Detector = Str( f, "detector" ), Severity = Str( f, "severity" ), Summary = Str( f, "summary" ), Count = (int)Ops.Num( f, "count", 1 ), NotABug = Bool( f, "not_a_bug" ) } );
		if ( about?["feed"] is JsonArray feed )
			foreach ( var line in feed ) if ( line is JsonValue v && v.TryGetValue<string>( out var text ) ) Feed.Add( ("", text) );
		Version++;
	}

	// -- the model -------------------------------------------------------------------------------------------

	public record Model( string Agent, string Id, string Label, bool Own, bool Playable );

	/// <summary>What a run can play with, as the brain lists it (autopilot/run_choice.py), and which it starts on.</summary>
	public static (Model[] All, Model Chosen) Models()
	{
		if ( AccountFrame?["run_choices"] is not JsonObject c ) return (Array.Empty<Model>(), null);
		var all = new List<Model>();
		if ( c["models"] is JsonArray listed )  // (Aura's: one entry a model, with the agents that play it)
			foreach ( var m in listed.OfType<JsonObject>() )
				all.Add( new Model( (m["agents"] as JsonArray)?.Select( a => (string)a ).FirstOrDefault() ?? "", Str( m, "id" ), Str( m, "label" ) + (Ops.Num( m, "cost_multiplier", 1 ) is var x && x != 1 ? $" ({x}x)" : ""), Bool( m, "own" ), Bool( m, "playable" ) ) );
		else if ( c["agents"] is JsonArray agents )
			foreach ( var a in agents.OfType<JsonObject>() )
				foreach ( var m in (a["models"] as JsonArray)?.OfType<JsonObject>() ?? Array.Empty<JsonObject>() )
					all.Add( new Model( Str( a, "id" ), Str( m, "id" ), agents.Count > 1 ? $"{Str( m, "label" )} · {Str( a, "label" )}" : Str( m, "label" ), Bool( m, "own" ), true ) );
		Model Find( string agent, string id, bool own ) => all.FirstOrDefault( m => m.Playable && m.Id == id && m.Own == own && (m.Agent == agent || c["models"] is not null) );
		var kept = (ProjectCookie?.Get( ModelCookie, "" ) ?? "").Split( '|' );  // (this project's own pick)
		var chosen = kept.Length == 3 && !Bool( c, "command_line" ) ? Find( kept[0], kept[1], kept[2] == "own" ) : null;
		return (all.ToArray(), chosen ?? Find( Str( c["chosen"], "agent" ), Str( c["chosen"], "model" ), Bool( c["chosen"], "own" ) ) ?? all.FirstOrDefault( m => m.Playable ));
	}

	/// <summary>Kept apart for Aura and for own keys: they don't offer the same models.</summary>
	static string ModelCookie => $"autopilot.model.{Str( AccountFrame, "mode" )}";
	public static void Pick( Model m ) => ProjectCookie?.Set( ModelCookie, $"{m.Agent}|{m.Id}|{(m.Own ? "own" : "")}" );

	/// <summary>Whether the person agreed to share runs with Ramen (Autopilot's settings on this computer): not unless they said so.</summary>
	public static bool Shares => Bool( Service.ReadJson( Path.Combine( Service.Folder, "preferences.json" ) ), "share_data" );

	// -- what the panel asks ---------------------------------------------------------------------------------

	static void Start( JsonObject run )
	{
		if ( !Welcomed || Active ) return;
		if ( Models().Chosen is { } model )
		{
			(run["agent"], run["model"]) = (model.Agent, model.Id);
			if ( model.Own || AccountFrame["run_choices"]["models"] is not null ) run["own"] = model.Own;
		}
		if ( Brief != "" ) run[Str( run, "kind" ) == "explore" ? "brief" : "design_brief"] = Brief;
		Begin( run );
		Say( "Starting" );
		AutopilotLink.Send( new JsonObject { ["type"] = "start", ["run"] = run } );
	}

	public static void Test( string prompt, int minutes )
	{
		if ( prompt.Trim() == "" ) { Say( "Say what to test first" ); return; }
		Start( new JsonObject { ["kind"] = "auto", ["prompt"] = prompt.Trim(), ["time_limit_minutes"] = minutes } );
	}

	public static void Explore( int minutes ) => Start( new JsonObject { ["kind"] = "explore", ["minutes"] = minutes } );

	public static void Stop()
	{
		AutopilotLink.Send( new JsonObject { ["type"] = "stop" } );
		Say( "Stopping" );
	}

	/// <summary>A hint, read while the attempt goes on; or a new direction, which ends the attempt now.</summary>
	public static void Steer( string text, bool redirect )
	{
		if ( !Active || !CanSteer || text.Trim() == "" ) return;
		var frame = new JsonObject { ["type"] = "steer", ["text"] = text.Trim() };
		if ( CanRedirect ) frame["mode"] = redirect ? "redirect" : "hint";
		AutopilotLink.Send( frame );
	}

	/// <summary>How the game is meant to work, in the person's words: sent with every run, kept in the project's cookies.</summary>
	public static string Brief
	{
		get => ProjectCookie?.Get( "autopilot.brief", "" ) ?? "";
		set => ProjectCookie?.Set( "autopilot.brief", value.Trim() );
	}

	/// <summary>Saves the instructions, unless the file changed since `was` was read.</summary>
	public static void Instruct( string text, string was ) => AutopilotLink.Send( new JsonObject { ["type"] = "instructions", ["text"] = text, ["base"] = was } );

	public static void SetDetectors( bool on ) => AutopilotLink.Send( new JsonObject { ["type"] = "detectors", ["enabled"] = on } );
	public static void SignIn() => AutopilotLink.Send( new JsonObject { ["type"] = "aura_sign_in" } );
	public static void SignOut() => AutopilotLink.Send( new JsonObject { ["type"] = "aura_sign_out" } );
	public static void CancelSignIn()
	{
		SignInUrl = "";
		AutopilotLink.Send( new JsonObject { ["type"] = "aura_sign_in_cancel" } );
		Say( "" );
	}

	/// <summary>How runs are paid for, as the other plugins' setup saves it: the brain writes it to Autopilot's own settings
	/// (keys go nowhere else, and are never kept here).</summary>
	public static void SaveSetup( bool aura, string agent, string provider, string decisionKey, string llmKey, bool share )
	{
		var frame = new JsonObject { ["type"] = "save_setup", ["access"] = aura ? "aura" : "own_keys", ["share"] = share };
		if ( !aura )
		{
			(frame["coding_agent"], frame["llm_provider"]) = (agent, provider);
			var keys = new JsonObject();
			if ( decisionKey.Trim() != "" ) keys["decision"] = decisionKey.Trim();
			if ( llmKey.Trim() != "" ) keys["llm"] = llmKey.Trim();
			frame["keys"] = keys;
		}
		AutopilotLink.Send( frame );
	}
}
