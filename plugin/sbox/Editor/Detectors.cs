// Checks made while the game plays, so glitches between the brain's steps are seen too, by the names and limits of Unity's:
// log_error, nan, out_of_world, long_fall, hitch, hud_fraction, teleport, actor_growth, clamp, over_max.

using Editor;
using Sandbox;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace AutopilotSbox;

public static class Detectors
{
	static readonly ConcurrentQueue<LogEvent> logs = new();
	static bool listening, enabled = true, wasRunning;
	static double longFall = 8, hitch = 0.75, hudEvery = 1, propertyEvery = 0.5, growthSeconds = 120, teleportFactor = 3, teleportMin = 1000, afterInput = 1, maxDistance;
	static HashSet<string> muted = new();
	static readonly Dictionary<string, int> counts = new();
	static RealTimeSince session, falling, frame;
	static bool isFalling;
	static RealTimeUntil nextBodies, nextHud, nextProperties;
	static double nextGrowth, lastTime, inputAt = -100;
	static string inputKey;
	static int agentFrames;
	static float bottom;
	static BBox? level;
	static bool measured;
	static readonly Dictionary<Guid, (Vector3 At, int Frames)> tracks = new();
	static readonly HashSet<Guid> born = new();
	static readonly List<Dictionary<string, int>> growth = new();

	/// <summary>The brain changed something itself: a jump in the next frames isn't the game's.</summary>
	public static void AgentMoved() => agentFrames = 3;
	public static void AgentPressed( string key ) => (inputKey, inputAt) = (key, Ops.GameTime);

	public static void Configure( JsonObject a )
	{
		if ( a["enabled"] is not null ) enabled = Ops.Bool( a, "enabled" );
		longFall = Ops.Num( a, "long_fall_seconds", longFall );
		hitch = Ops.Num( a, "hitch_seconds", hitch );
		hudEvery = Ops.Num( a, "hud_every", hudEvery );
		propertyEvery = Ops.Num( a, "property_every", propertyEvery );
		growthSeconds = Ops.Num( a, "growth_seconds", growthSeconds );
		teleportFactor = Ops.Num( a, "teleport_factor", teleportFactor );
		teleportMin = Ops.Num( a, "teleport_min", teleportMin );
		afterInput = Ops.Num( a, "teleport_after_input_seconds", afterInput );
		maxDistance = Ops.Num( a, "max_distance", maxDistance );
		if ( a["mute"] is JsonArray names ) muted = names.Select( x => ((string)x ?? "").Trim() ).Where( x => x != "" ).ToHashSet();
	}

	static void OnLog( LogEvent e )
	{
		if ( Launched.Here ) Launched.Write( $"[{e.Level}] {e.Logger}: {e.Message}" );
		if ( e.Level == LogLevel.Error && logs.Count < 500 && e.Message?.StartsWith( "[Autopilot]" ) != true ) logs.Enqueue( e );
	}

	/// <summary>Again after a code reload: what listened was the old code.</summary>
	public static void Listen( bool on )
	{
		if ( on == listening ) return;
		if ( on ) EditorUtility.AddLogger( OnLog ); else EditorUtility.RemoveLogger( OnLog );
		listening = on;
	}

	static void Reset()
	{
		counts.Clear();
		tracks.Clear();
		growth.Clear();
		born.Clear();
		(session, nextBodies, nextHud, nextProperties) = (0, 0, 0, 0);
		(nextGrowth, lastTime, isFalling, measured, agentFrames, inputKey) = (0, 0, false, false, 0, null);
	}

	static void Report( string detector, string severity, string summary, string signature, GameObject actor = null, JsonObject details = null )
	{
		var after = detector == "teleport" ? signature.IndexOf( " after ", StringComparison.Ordinal ) : -1;
		if ( muted.Contains( detector ) || muted.Contains( signature ) || (after >= 0 && muted.Contains( signature[..after] )) ) return;
		var count = counts[signature] = counts.GetValueOrDefault( signature ) + 1;
		if ( count is not (1 or 10 or 100 or 1000) ) return;
		var finding = new JsonObject
		{
			["detector"] = detector, ["severity"] = severity, ["summary"] = summary, ["signature"] = signature, ["t"] = Ops.GameTime,
			["details"] = details ?? new JsonObject(), ["count"] = count, ["source"] = "engine",
		};
		if ( actor.IsValid() ) { finding["actor"] = World.PathOf( actor ); finding["where"] = Kit.Point( actor.WorldPosition ); }
		AutopilotLink.Event( new JsonObject { ["kind"] = "finding", ["finding"] = finding } );
	}

	static string Cut( string s, int n ) => s.Length > n ? s[..n] : s;
	static string Label( GameObject go ) => go.Components.GetAll( FindMode.EverythingInSelf ).Select( c => c.GetType() ).FirstOrDefault( World.IsGameType )?.Name ?? Regex.Replace( go.Name, @"\s*\(\d+\)$", "" );

	public static void Tick()
	{
		var took = (double)frame;
		frame = 0;
		var scene = Game.IsPlaying && Game.ActiveScene.IsValid() && !Game.ActiveScene.IsLoading ? Game.ActiveScene : null;
		if ( scene is not null != wasRunning )
		{
			wasRunning = scene is not null;
			Reset();
			if ( scene is not null ) foreach ( var g in scene.GetAllObjects( false ) ) born.Add( g.Id );
			AutopilotLink.Event( new JsonObject { ["kind"] = "session", ["running"] = wasRunning, ["scene"] = scene?.Source?.ResourcePath ?? "" } );
		}
		while ( logs.TryDequeue( out var e ) )
		{
			if ( scene is null ) continue;
			var message = e.Message ?? "";
			var stack = string.Join( "\n", (e.Exception?.StackTrace ?? e.Stack ?? "").Split( '\n' ).Take( 4 ) ).TrimEnd();
			var category = e.Exception is null ? "Error" : "Exception";
			AutopilotLink.Event( new JsonObject { ["kind"] = "log", ["verbosity"] = "Error", ["category"] = category, ["message"] = Cut( stack == "" ? message : $"{message}\n{stack}", 2000 ) } );
			var first = message.Split( '\n' )[0];
			if ( enabled ) Report( "log_error", "error", $"{(category == "Error" ? "Error logged" : "Exception")}: {Cut( first, 300 )}", "log_error:" + Cut( Regex.Replace( first, @"\d+", "#" ), 160 ), null, new JsonObject { ["type"] = category, ["message"] = Cut( message, 2000 ) } );
		}
		if ( scene is null || !enabled || Game.IsPaused ) return;
		var body = Body.Find();
		if ( session > 2 && took > hitch ) Report( "hitch", "warning", $"A frame took {took:0.00} s (hitch)", "hitch", null, new JsonObject { ["seconds"] = Math.Round( took, 3 ) } );
		if ( nextBodies ) { nextBodies = 0.5f; Bodies( scene, body ); }
		if ( hudEvery > 0 && nextHud ) { nextHud = (float)hudEvery; HudFractions(); }
		if ( propertyEvery > 0 && nextProperties ) { nextProperties = (float)propertyEvery; Numbers( scene ); }
		var now = Ops.GameTime;
		if ( now > lastTime ) Teleports( scene, body, now - lastTime );
		lastTime = now;
		if ( now >= nextGrowth ) { nextGrowth = now + 10; Growth( scene ); }
	}

	static void Measure( Scene scene )
	{
		if ( measured ) return;
		measured = true;
		var boxes = scene.GetAllComponents<Collider>().Where( c => !c.IsTrigger && c.Components.GetInAncestorsOrSelf<Rigidbody>() is null && c.Components.GetInAncestorsOrSelf<PlayerController>() is null ).Select( c => c.GetWorldBounds() ).Where( b => b.Mins.IsFinite && b.Maxs.IsFinite ).ToArray();
		level = boxes.Length > 0 ? BBox.FromBoxes( boxes ) : null;
		bottom = (level?.Mins.z ?? 0) - 10000 / Kit.Cm;  // (100 m under it)
	}

	static bool Beyond( Vector3 p )
	{
		var far = MathF.Max( MathF.Abs( p.x ), MathF.Max( MathF.Abs( p.y ), MathF.Abs( p.z ) ) ) * Kit.Cm;
		if ( maxDistance > 0 ) return far > maxDistance;
		if ( far <= 1_000_000 ) return false;  // (10 km)
		return level is not { } l || !l.Grow( MathF.Max( l.Size.Length * 0.5f, 500_000 / Kit.Cm ) ).Contains( p );
	}

	static void Bodies( Scene scene, Body body )
	{
		Measure( scene );
		var all = scene.GetAllComponents<Rigidbody>().Where( r => r.MotionEnabled ).Select( r => r.GameObject ).Take( 2000 ).ToHashSet();
		if ( body is not null ) all.Add( body.Go );
		foreach ( var go in all )
		{
			var (p, label) = (go.WorldPosition, Label( go ));
			if ( !p.IsFinite || !go.WorldScale.IsFinite || float.IsNaN( go.WorldRotation.x ) ) Report( "nan", "error", $"{label} has an invalid (NaN or infinite) transform", "nan:" + label );
			else if ( p.z < bottom ) Report( "out_of_world", "warning", $"{label} is {(bottom - p.z) * Kit.Cm / 100 + 100:0} m below the level", "out_of_world:" + label, go );
			else if ( Beyond( p ) ) Report( "out_of_world", "warning", $"{label} is beyond the world bounds", "out_of_world:" + label, go );
		}
		if ( body is null || !body.Physical || body.OnGround || body.Velocity.z > -20 ) { isFalling = false; return; }
		if ( !isFalling ) (isFalling, falling) = (true, 0);
		else if ( falling > longFall ) Report( "long_fall", "warning", $"{Label( body.Go )} has been falling for {(double)falling:0} s (fell through the floor or off the level?)", "long_fall:" + Label( body.Go ), body.Go );
	}

	static void HudFractions()
	{
		foreach ( var (id, node) in Ui.Texts() )
			foreach ( Match m in Regex.Matches( (string)node, @"(?<![\d.])(\d{1,9})\s*/\s*(\d{1,9})(?![\d.])" ) )
			{
				long a = long.Parse( m.Groups[1].Value ), b = long.Parse( m.Groups[2].Value );
				if ( b > 0 && a > b ) Report( "hud_fraction", "warning", $"On-screen text {id} shows {a}/{b}", "hud_fraction:" + id, null, new JsonObject { ["text"] = (string)node } );
			}
	}

	static void Teleports( Scene scene, Body body, double delta )
	{
		var agent = agentFrames > 0;
		if ( agent ) agentFrames--;
		var all = scene.GetAllComponents<CharacterController>().Select( c => c.GameObject ).ToHashSet();
		if ( body is not null ) all.Add( body.Go );
		foreach ( var go in all )
		{
			var at = go.WorldPosition;
			var (was, frames) = tracks.TryGetValue( go.Id, out var t ) ? t : (at, 0);
			tracks[go.Id] = (at, frames + 1);
			if ( frames <= 5 || agent ) continue;
			var speed = go == body?.Go ? MathF.Max( body.Velocity.Length, body.WalkSpeed ?? 0 ) : go.Components.Get<CharacterController>().Velocity.Length;
			double moved = (at - was).Length * Kit.Cm, allowed = Math.Max( teleportMin, teleportFactor * speed * Kit.Cm * delta );
			if ( moved <= allowed ) continue;
			var label = Label( go );
			var details = new JsonObject { ["from"] = Kit.Point( was ), ["to"] = Kit.Point( at ), ["moved"] = Math.Round( moved ), ["allowed"] = Math.Round( allowed ) };
			var summary = $"{label} moved {moved:0} units in one frame (at most {allowed:0} expected)";
			var since = Ops.GameTime - inputAt;
			if ( inputKey is not null && since >= 0 && since <= afterInput )
			{
				details["after_input"] = new JsonObject { ["key"] = inputKey, ["seconds"] = Math.Round( since, 2 ) };
				Report( "teleport", "info", $"{summary} right after the agent pressed {inputKey}", $"teleport:{label} after {inputKey}", go, details );
			}
			else Report( "teleport", "suspicion", summary, "teleport:" + label, go, details );
		}
	}

	static void Growth( Scene scene )
	{
		growth.Add( scene.GetAllObjects( true ).Where( g => g is not Scene && !born.Contains( g.Id ) ).GroupBy( Label ).ToDictionary( g => g.Key, g => g.Count() ) );
		var needed = Math.Max( 2, (int)Math.Round( growthSeconds / 10 ) + 1 );
		while ( growth.Count > needed ) growth.RemoveAt( 0 );
		if ( growth.Count < needed ) return;
		foreach ( var (label, last) in growth[^1] )
		{
			var seen = growth.Select( g => g.GetValueOrDefault( label ) ).ToArray();
			if ( last < 2 * seen[0] || last - seen[0] < 50 || seen.Zip( seen.Skip( 1 ) ).Any( p => p.Second < p.First ) ) continue;
			Report( "actor_growth", "warning", $"{label} objects kept growing from {seen[0]} to {last} in {growthSeconds:0} s (a possible leak)", "actor_growth:" + label, null, new JsonObject { ["from"] = seen[0], ["to"] = last, ["seconds"] = growthSeconds } );
		}
	}

	// -- numbers out of their range --------------------------------------------------------------------------

	class Checked { public MemberInfo Member, Max; public double? Low, High; }
	static readonly Dictionary<string, List<Checked>> checks = new();

	static Type TypeOf( MemberInfo m ) => m is PropertyInfo p ? p.PropertyType : ((FieldInfo)m).FieldType;
	static double Read( MemberInfo m, object o ) => Convert.ToDouble( m is PropertyInfo p ? p.GetValue( o ) : ((FieldInfo)m).GetValue( o ) );
	static string Plain( string name ) => name.TrimStart( '_' );

	static List<Checked> ChecksOf( Type type )
	{
		if ( checks.TryGetValue( type.FullName, out var list ) ) return list;
		list = checks[type.FullName] = new();
		var all = new Dictionary<string, MemberInfo>( StringComparer.OrdinalIgnoreCase );
		for ( var t = type; t is not null && World.IsGameType( t ); t = t.BaseType )
			foreach ( var m in t.GetMembers( World.Members | BindingFlags.DeclaredOnly ) )
				// (only properties that just hold a value, or carry [Property]: another's getter may do work)
				if ( (m is FieldInfo f && !f.Name.StartsWith( '<' ) || m is PropertyInfo { CanRead: true, CanWrite: true } p && p.GetIndexParameters().Length == 0) && (TypeOf( m ) == typeof( float ) || TypeOf( m ) == typeof( int ) || TypeOf( m ) == typeof( double ) || TypeOf( m ) == typeof( long )) )
					all.TryAdd( Plain( m.Name ), m );
		foreach ( var (name, m) in all )
		{
			var c = new Checked { Member = m };
			if ( m.GetCustomAttribute<RangeAttribute>() is { } range ) (c.Low, c.High) = (range.Min, range.Max);
			if ( !name.StartsWith( "max", StringComparison.OrdinalIgnoreCase ) && !name.EndsWith( "Max" ) ) c.Max = all.GetValueOrDefault( "Max" + name ) ?? all.GetValueOrDefault( name + "Max" );
			if ( c.Low is not null || c.Max is not null ) list.Add( c );
		}
		return list;
	}

	static void Numbers( Scene scene )
	{
		foreach ( var c in scene.GetAllComponents<Component>().Where( c => World.IsGameType( c.GetType() ) ) )
			foreach ( var check in ChecksOf( c.GetType() ) )
			{
				double v, max;
				try { v = Read( check.Member, c ); max = check.Max is null ? 0 : Read( check.Max, c ); }
				catch ( TargetInvocationException ) { continue; }
				string type = c.GetType().Name, name = Plain( check.Member.Name );
				if ( v < check.Low - 1e-4 || v > check.High + 1e-4 )
					Report( "clamp", "warning", $"{type} {name} is {v:0.###}, outside its allowed range {check.Low}..{check.High}", $"clamp:{type}.{name}", c.GameObject, new JsonObject { ["property"] = name, ["value"] = Math.Round( v, 3 ), ["clamp"] = $"[{check.Low}, {check.High}]" } );
				if ( max > 0 && v > max + 1e-4 )
					Report( "over_max", "warning", $"{type} {name} is {v:0.###}, above {Plain( check.Max.Name )} {max:0.###}", $"over_max:{type}.{name}", c.GameObject, new JsonObject { ["property"] = name, ["value"] = Math.Round( v, 3 ), ["max_property"] = Plain( check.Max.Name ), ["max"] = Math.Round( max, 3 ) } );
			}
	}
}
