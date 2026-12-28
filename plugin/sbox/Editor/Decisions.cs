// A run's decisions, step by step: what the agent saw, what it could do, how sure it was of each, and what it did. The
// brain sends one `jev` frame a decision to a panel on the same machine that asked for them (the hello's `inspect`).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

public sealed class Decision
{
	public int Number, Episode;
	public double Time, Ms;
	public string Tag = "", Chosen = "", Doing = "", Saw = "";
	public List<(string Option, double Chance)> Options = new();

	/// <summary>Whether it changed what the agent was doing.</summary>
	public bool Changed => Tag is not ("KEEP" or "HELD");
	public double Chance => Options.FirstOrDefault( o => o.Option == Chosen ).Chance;

	/// <summary>The whole of it in words.</summary>
	public string Told()
	{
		var s = new StringBuilder( $"#{Number}, episode {Episode}, {Run.Clock( Time )} of game time\n" );
		s.Append( Tag switch
		{
			"START" => $"Started: {Chosen}", "SWITCH" => $"Switched to: {Chosen}", "KEEP" => $"Went on with: {Chosen}",
			"HELD" => $"Leaned to {Chosen}, but not enough to leave {(Doing != "" ? Doing : "what it was doing")}", "DROPPED" => "Not used: it came too late", _ => $"{Tag} {Chosen}",
		} );
		s.Append( $"\nDecided in {Ms:0} ms\n\nWhat it could do\n" );
		foreach ( var (option, chance) in Options ) s.Append( $"{chance * 100,3:0}%  {option}\n" );
		return s.Append( $"\nWhat it saw\n{Saw}" ).ToString();
	}

	public JsonObject Kept() => new()
	{
		["n"] = Number, ["episode"] = Episode, ["t"] = Time, ["ms"] = Ms, ["tag"] = Tag, ["chosen"] = Chosen, ["doing"] = Doing, ["saw"] = Saw,
		["options"] = new JsonObject( Options.DistinctBy( o => o.Option ).Select( o => new KeyValuePair<string, JsonNode>( o.Option, o.Chance ) ) ),
	};

	static List<(string, double)> Chances( JsonNode options ) => options is not JsonObject all ? new() : all.Where( o => o.Value is JsonValue v && v.GetValueKind() == JsonValueKind.Number ).Select( o => (o.Key, (double)o.Value) ).OrderByDescending( o => o.Item2 ).ToList();

	public static Decision FromKept( JsonObject k ) => new()
	{
		Number = (int)Ops.Num( k, "n", 0 ), Episode = (int)Ops.Num( k, "episode", 1 ), Time = Ops.Num( k, "t", 0 ), Ms = Ops.Num( k, "ms", 0 ), Tag = Ops.Str( k, "tag" ), Chosen = Ops.Str( k, "chosen" ),
		Doing = Ops.Str( k, "doing" ), Saw = Ops.Str( k, "saw" ), Options = Chances( k["options"] ),
	};

	/// <summary>A `jev` frame.</summary>
	public static Decision FromFrame( JsonObject m )
	{
		static JsonObject In( JsonNode o, string k ) => (o as JsonObject)?[k] as JsonObject ?? new();
		var summary = Ops.Str( In( m, "decided" ), "summary" ).Split( ':', 2 );
		var state = In( In( m, "input" ), "state" );
		var saw = new StringBuilder();
		Words( saw, state["situation"] ?? new JsonObject( state.Where( s => s.Key is not "goal" ).Select( s => new KeyValuePair<string, JsonNode>( s.Key, s.Value?.DeepClone() ) ) ), "" );
		return new Decision
		{
			Number = (int)Ops.Num( m, "step", 0 ), Time = Ops.Num( m, "t", 0 ), Ms = Math.Round( Ops.Num( In( m, "seconds" ), "jev", 0 ) * 1000 ),
			Tag = summary[0].Trim() switch { "started" => "START", "kept" => "KEEP", "switched" => "SWITCH", "kept_running" => "HELD", "dropped" => "DROPPED", var other => other.ToUpperInvariant() },
			Chosen = (In( m, "decided" )["chosen"] as JsonArray)?.OfType<JsonValue>().Select( c => c.ToString() ).FirstOrDefault() ?? (summary.Length > 1 ? summary[1].Trim() : ""),
			Doing = Ops.Str( In( state, "now_doing" ), "option" ), Options = Chances( In( In( m, "output" ), "answers" )["pick"] ),
			Saw = saw.Length > 6000 ? saw.ToString( 0, 6000 ) + "…" : saw.ToString().TrimEnd(),
		};
	}

	/// <summary>Data as lines of words: a name and its value each, what is inside another further in.</summary>
	static void Words( StringBuilder to, JsonNode node, string indent )
	{
		static string Plain( JsonNode v ) => v is null ? "none" : v is JsonValue x && x.TryGetValue<bool>( out var yes ) ? yes ? "yes" : "no" : v.ToString();
		if ( node is JsonObject o )
			foreach ( var (key, value) in o )
			{
				var name = key.Replace( '_', ' ' );
				if ( value is JsonObject { Count: > 0 } or JsonArray { Count: > 0 } && !(value is JsonArray flat && flat.All( v => v is null or JsonValue )) ) { to.Append( $"{indent}{name}\n" ); Words( to, value, indent + "    " ); }
				else to.Append( $"{indent}{name}: {(value is JsonArray list ? list.Count == 0 ? "none" : string.Join( ", ", list.Select( Plain ) ) : value is JsonObject ? "none" : Plain( value ))}\n" );
			}
		else if ( node is JsonArray a )
			foreach ( var item in a )
				if ( item is JsonObject or JsonArray ) { to.Append( $"{indent}-\n" ); Words( to, item, indent + "    " ); } else to.Append( $"{indent}{Plain( item )}\n" );
		else to.Append( $"{indent}{Plain( node )}\n" );
	}
}

/// <summary>The decisions of the run going, or of the one shown.</summary>
public static class Decisions
{
	const int Most = 5000;
	const string FileName = "decisions.jsonl";
	public static readonly List<Decision> All = new();
	public static int Version;

	public static void Clear()
	{
		All.Clear();
		Version++;
	}

	public static void Add( JsonObject frame )
	{
		var d = Decision.FromFrame( frame );
		// (each episode counts its decisions from 1)
		d.Episode = All.Count == 0 ? 1 : All[^1].Episode + (d.Number <= All[^1].Number ? 1 : 0);
		if ( All.Count >= Most ) All.RemoveAt( 0 );
		All.Add( d );
		Version++;
	}

	public static void Keep( string folder )
	{
		if ( All.Count > 0 ) File.WriteAllLines( Path.Combine( folder, FileName ), All.Select( d => d.Kept().ToJsonString() ) );
	}

	public static void Read( string folder )
	{
		Clear();
		var path = Path.Combine( folder, FileName );
		if ( folder == "" || !File.Exists( path ) ) return;
		try
		{
			foreach ( var line in File.ReadLines( path ) )
				if ( JsonNode.Parse( line ) is JsonObject kept ) All.Add( Decision.FromKept( kept ) );
		}
		catch ( Exception e ) when ( e is IOException or UnauthorizedAccessException or JsonException ) { }  // (what could be read is shown)
	}
}
