// watch: what changes about some objects over a while: moved, turned, resized; and with `drawn`, as the player sees them:
// parts shown or hidden, effects, lights and animations starting and stopping, a body going limp (as Unity's plugin).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

public static class Watch
{
	class Sample
	{
		public string Path;
		public GameObject Go, Of;  // Of: the watched thing it is a part of
		public Vector3 Pos, Scale;
		public Rotation Rot;
		public bool Taken;
		public readonly Dictionary<string, double> Found = new();
	}

	class Look
	{
		public HashSet<string> Parts = new(), Effects = new(), Animations = new();
		public int Lights;
		public bool Limp;
	}

	class Thing
	{
		public string Path;
		public GameObject Go;
		public Rotation Start;
		public Look Last;
		public readonly List<(double T, string What, string Asset)> Found = new();
		public void Note( double t, string what, string asset )
		{
			if ( !Found.Any( f => f.What == what && f.Asset == asset ) ) Found.Add( (t, what, asset) );
		}
	}

	static Look LookOf( GameObject go )
	{
		var look = new Look();
		foreach ( var c in go.Components.GetAll( FindMode.EnabledInSelfAndDescendants ) )
		{
			if ( c is ModelRenderer r && r.Tint.a > 0.01f && r.Model is not null ) look.Parts.Add( r.Model.ResourceName ?? r.Model.Name );
			if ( c is SkinnedModelRenderer s && !string.IsNullOrEmpty( s.Sequence?.Name ) ) look.Animations.Add( s.Sequence.Name );
			if ( c is ParticleEffect p && p.ParticleCount > 0 ) look.Effects.Add( c.GameObject.Name );
			if ( c is Light ) look.Lights++;
			if ( c is ModelPhysics { MotionEnabled: true } ) look.Limp = true;
		}
		return look;
	}

	static IEnumerable<GameObject> Parts( GameObject go, int count )
	{
		var drawn = go.Components.GetAll<ModelRenderer>( FindMode.EnabledInSelfAndDescendants ).ToArray();
		if ( drawn.Length > 0 ) yield return go;
		foreach ( var r in drawn.Where( r => r.GameObject != go && r is not SkinnedModelRenderer ).OrderByDescending( r => r.Bounds.Size.LengthSquared ).Take( count ) ) yield return r.GameObject;
	}

	static bool Resized( Vector3 a, Vector3 b, double by )
	{
		bool One( float now, float then ) => Math.Abs( now - then ) > Math.Abs( then ) * by + 1e-6;
		return One( a.x, b.x ) || One( a.y, b.y ) || One( a.z, b.z );
	}

	static void Take( Sample s, Dictionary<GameObject, Thing> things, double t, double moved, double turned, double resized )
	{
		if ( !s.Go.IsValid() ) return;
		Vector3 pos;
		Rotation rot;
		if ( s.Of is null ) (pos, rot) = (s.Go.WorldPosition, s.Go.WorldRotation);
		else
		{
			if ( !s.Of.IsValid() ) return;
			// (a part: where it is in the thing's frame, as the thing was turned when the watch began)
			var back = things[s.Of].Start.Inverse;
			(pos, rot) = (back * (s.Go.WorldPosition - s.Of.WorldPosition), back * s.Go.WorldRotation);
		}
		var scale = s.Go.WorldScale;
		if ( !s.Taken ) { (s.Pos, s.Rot, s.Scale, s.Taken) = (pos, rot, scale, true); return; }
		if ( (pos - s.Pos).Length * Kit.Cm > moved ) s.Found.TryAdd( "moved", t );
		if ( rot.Distance( s.Rot ) > turned ) s.Found.TryAdd( "turned", t );
		if ( Resized( scale, s.Scale, resized ) ) s.Found.TryAdd( "changed size", t );
	}

	static void Compare( Thing w, double t )
	{
		if ( !w.Go.IsValid() ) return;
		var now = LookOf( w.Go );
		var was = w.Last;
		w.Last = now;
		if ( was is null ) return;
		void Both( HashSet<string> a, HashSet<string> b, string on, string off )
		{
			foreach ( var x in b.Except( a ) ) w.Note( t, on, x );
			foreach ( var x in a.Except( b ) ) w.Note( t, off, x );
		}
		Both( was.Parts, now.Parts, "part shown", "part hidden" );
		Both( was.Effects, now.Effects, "effect started", "effect stopped" );
		Both( was.Animations, now.Animations, "animation started", "animation ended" );
		if ( now.Lights != was.Lights ) w.Note( t, now.Lights > was.Lights ? "light on" : "light off", "" );
		if ( now.Limp && !was.Limp ) w.Note( t, "went limp", "" );
	}

	public static Func<JsonNode> Start( JsonObject args, out float seconds )
	{
		var drawn = Ops.Bool( args, "drawn" );
		var count = (int)Math.Clamp( Ops.Num( args, "parts", 3 ), 0, 16 );
		double moved = Ops.Num( args, "moved", 2 ), turned = Ops.Num( args, "turned", 1 ), resized = Ops.Num( args, "resized", 0.02 );
		var samples = new List<Sample>();
		var things = new Dictionary<GameObject, Thing>();
		foreach ( var o in args["objects"] as JsonArray ?? new JsonArray() )
		{
			var path = (string)o;
			var r = World.Resolve( path );
			if ( drawn && r is GameObject thing )
			{
				if ( !things.TryAdd( thing, new Thing { Path = path, Go = thing, Start = thing.WorldRotation } ) ) continue;
				foreach ( var part in Parts( thing, count ) ) samples.Add( new Sample { Path = part == thing ? path : World.PathOf( part ), Go = part, Of = part == thing ? null : thing } );
			}
			else if ( (r as GameObject ?? (r as Component)?.GameObject) is { } go ) samples.Add( new Sample { Path = path, Go = go } );
		}
		var length = (float)Math.Clamp( Ops.Num( args, "seconds", 0.6 ), 0, 120 );
		seconds = length + 15;
		RealTimeUntil end = length;
		return () =>
		{
			var t = Ops.GameTime;
			foreach ( var w in things.Values ) Compare( w, t );
			foreach ( var s in samples ) Take( s, things, t, moved, turned, resized );
			if ( !end ) return null;
			var changes = new List<(double T, JsonObject Change)>();
			foreach ( var s in samples ) foreach ( var (what, at) in s.Found ) changes.Add( (at, new JsonObject { ["t"] = at, ["object"] = s.Path, ["what"] = what }) );
			foreach ( var w in things.Values ) foreach ( var f in w.Found ) changes.Add( (f.T, new JsonObject { ["t"] = f.T, ["object"] = w.Path, ["what"] = f.What, ["asset"] = f.Asset }) );
			var result = new JsonObject { ["changes"] = new JsonArray( changes.OrderBy( c => c.T ).Select( c => (JsonNode)c.Change ).ToArray() ) };
			if ( drawn ) result["drawn"] = true;
			return result;
		};
	}
}
