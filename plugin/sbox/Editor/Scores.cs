// What the game sends to s&box's services while Autopilot plays: scores (stats: what leaderboards are made of) and
// achievements. It is held back, so a test never reaches a real leaderboard, and told to the brain (the `scores` op).

using Editor;
using Sandbox;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;
using System.Threading.Tasks;

namespace AutopilotSbox;

/// <summary>Stands in for one of the engine's services: what sends is kept here, the rest goes on to the real one.</summary>
public class Withheld : DispatchProxy
{
	public object Real;

	protected override object Invoke( MethodInfo method, object[] args )
	{
		if ( method.Name == "Submit" ) return Scores.Submit( args[0], rest => (Task)method.Invoke( Real, new[] { rest } ) );
		if ( !method.Name.StartsWith( "Unlock" ) || !Scores.Unlock( args[0] as string, args[1] as string ) ) return method.Invoke( Real, args );
		if ( method.ReturnType == typeof( Task ) ) return Task.CompletedTask;
		var answer = method.ReturnType.GetGenericArguments()[0];
		return typeof( Task ).GetMethod( nameof( Task.FromResult ) ).MakeGenericMethod( answer ).Invoke( null, new[] { Activator.CreateInstance( answer ) } );
	}
}

public static class Scores
{
	const BindingFlags Any = BindingFlags.Static | BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
	static readonly string[] services = { "Stats", "Achievements" };
	static readonly Dictionary<string, object> real = new();
	static readonly List<JsonObject> taken = new();
	static readonly HashSet<string> unlocked = new();
	static string game = "0", problem;
	static RealTimeSince played;

	static Type Backend => AppDomain.CurrentDomain.GetAssemblies().FirstOrDefault( a => a.GetName().Name == "Sandbox.Services" )?.GetType( "Sandbox.Backend" );
	static IList Pending => typeof( Sandbox.Application ).Assembly.GetType( "Sandbox.Api+Stats" )?.GetField( "Pending", Any )?.GetValue( null ) as IList;
	static string GameId => typeof( Sandbox.Application ).GetProperty( "GameId", Any )?.GetValue( null )?.ToString();
	/// <summary>Whether what the game sends would count: s&amp;box drops the scores of a game that isn't on the Workshop.</summary>
	public static bool OnWorkshop => GameId is not (null or "0");
	static object Of( object o, string name ) => o.GetType().GetProperty( name, Any )?.GetValue( o );

	/// <summary>From now until play has ended. None of this is public API: when an engine update moved it, the answer says so.</summary>
	public static void Hold()
	{
		played = 0;
		if ( real.Count > 0 || problem is not null ) return;
		try
		{
			if ( Pending is null || GameId is null ) throw new MissingMemberException( "Sandbox.Api.Stats" );
			foreach ( var name in services )
			{
				var service = Backend.GetProperty( name, Any );
				var now = service.GetValue( null );
				if ( now is null ) continue;  // (offline: nothing is sent)
				var ours = (Withheld)DispatchProxy.Create( service.PropertyType, typeof( Withheld ) );
				ours.Real = now;
				service.GetSetMethod( true ).Invoke( null, new object[] { ours } );
				real[name] = now;
			}
		}
		catch ( Exception e )
		{
			Release();
			problem = $"this s&box version keeps its services elsewhere ({(e.InnerException ?? e).Message}): scores are sent as in any play";
			Log.Warning( $"[Autopilot] {problem}" );
		}
	}

	static void Release()
	{
		foreach ( var (name, service) in real ) Backend.GetProperty( name, Any ).GetSetMethod( true ).Invoke( null, new[] { service } );
		real.Clear();
	}

	/// <summary>A new play: nothing sent yet.</summary>
	public static void Begin()
	{
		Drop();
		lock ( taken ) { taken.Clear(); unlocked.Clear(); }
		Hold();
	}

	/// <summary>After a code reload the stand-ins are the old code's.</summary>
	public static void Reloaded()
	{
		if ( real.Count == 0 ) return;
		Release();
		Hold();
	}

	public static void Tick()
	{
		if ( real.Count == 0 ) return;
		if ( Game.IsPlaying ) { played = 0; if ( OnWorkshop ) game = GameId; }
		else if ( played > 2 ) { Drop(); Release(); }  // (a restart stops play for a moment)
	}

	/// <summary>What the engine was still to send of this game's.</summary>
	static void Drop()
	{
		if ( real.Count == 0 || Pending is not { } pending ) return;
		for ( var i = pending.Count - 1; i >= 0; i-- ) if ( Ours( pending[i] ) ) pending.RemoveAt( i );
	}

	static bool Ours( object record ) => Of( record, "Package" ) as string is { } package && package != "0" && (package == game || package == GameId);

	public static Task Submit( object batch, Func<object, Task> send )
	{
		var events = (Array)Of( batch, "Events" );
		var rest = new List<object>();
		lock ( taken ) foreach ( var e in events ) if ( Ours( e ) ) taken.Add( Told( e ) ); else rest.Add( e );
		if ( rest.Count == events.Length ) return send( batch );
		if ( rest.Count == 0 ) return Task.CompletedTask;
		var others = Array.CreateInstance( events.GetType().GetElementType(), rest.Count );
		for ( var i = 0; i < rest.Count; i++ ) others.SetValue( rest[i], i );
		return send( new { Events = others, Launch = Of( batch, "Launch" ) } );
	}

	public static bool Unlock( string package, string name )
	{
		if ( package != game && package != GameId ) return false;
		lock ( taken ) unlocked.Add( name );
		return true;
	}

	static JsonObject Told( object e )
	{
		var o = new JsonObject
		{
			["name"] = (string)Of( e, "Name" ), ["how"] = (bool)Of( e, "IsIncrement" ) ? "added" : "set",
			["value"] = World.ToJson( (double)Of( e, "Value" ) ), ["calls"] = (int)Of( e, "Compounds" ),
		};
		if ( Of( e, "Data" ) is IDictionary { Count: > 0 } data ) o["data"] = System.Text.Json.JsonSerializer.SerializeToNode( data );
		return o;
	}

	/// <summary>Each score since play began: the last value set, or all that was added.</summary>
	public static JsonNode Answer()
	{
		var scores = new Dictionary<string, JsonObject>();
		lock ( taken )
		{
			foreach ( var e in taken.Concat( (Pending?.Cast<object>() ?? Enumerable.Empty<object>()).Where( Ours ).Select( Told ) ) )
			{
				var key = $"{e["name"]} {e["how"]}";
				var one = (JsonObject)e.DeepClone();
				if ( scores.TryGetValue( key, out var had ) )
				{
					one["calls"] = (int)had["calls"] + (int)one["calls"];
					if ( (string)one["how"] == "added" && had["value"] is JsonValue a && one["value"] is JsonValue b && a.TryGetValue<double>( out var x ) && b.TryGetValue<double>( out var y ) ) one["value"] = x + y;
				}
				scores[key] = one;
			}
			var o = new JsonObject
			{
				["held"] = real.Count > 0, ["scores"] = new JsonArray( scores.Values.ToArray<JsonNode>() ),
				["achievements"] = new JsonArray( unlocked.Select( n => (JsonNode)n ).ToArray() ),
			};
			if ( problem is not null ) o["why"] = problem;
			else if ( !OnWorkshop ) o["why"] = "this game isn't on the Workshop yet, so s&box drops the scores it sends: nothing to read";
			return o;
		}
	}
}
