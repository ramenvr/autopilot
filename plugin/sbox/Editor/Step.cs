// timestep: each frame of the game the same length, however long it really took, so a replay's frames are the same ones.
// The engine gives the game RealTime.Delta, set as the frame begins (EngineLoop.RunFrame): ours goes over it in between,
// where the engine finishes what waits for the next frame (FrameStartWaiters). Neither is public API.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace AutopilotSbox;

public static class Step
{
	const BindingFlags Any = BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
	static MethodInfo nextFrame, setDelta;
	static double fps;  // (0: off)
	static double due;
	static RealTimeSince unlinked;

	public static bool Fixed => fps > 0;

	public static JsonNode Set( JsonObject args )
	{
		if ( !Ops.Bool( args, "fixed" ) ) { fps = 0; return new JsonObject(); }
		World.Scene();
		if ( Networking.IsActive && !Networking.IsHost ) throw new OpError( "the game's server keeps the time: a client's can't be fixed", 409 );
		nextFrame ??= typeof( Scene ).Assembly.GetType( "Sandbox.FrameStartWaiters" )?.GetMethod( "Next", Any );
		setDelta ??= typeof( RealTime ).GetProperty( "Delta", Any )?.GetSetMethod( true );
		if ( nextFrame is null || setDelta is null ) throw new OpError( $"this s&box version ({Sandbox.Application.Version}) keeps time another way than Autopilot knows", 501 );
		fps = Math.Clamp( Math.Round( Ops.Num( args, "fps", 30 ) ), 1, 1000 );
		due = RealTime.NowDouble;
		return new JsonObject { ["note"] = $"each frame's game time is 1/{fps} s, and no more than {fps} frames are played a second" };
	}

	public static void Off() => fps = 0;

	/// <summary>Each editor frame, the game's done: waits until the next one is due (else the game would play too fast), and
	/// has its length set as it begins.</summary>
	public static void Tick( bool linked )
	{
		if ( linked ) unlinked = 0;
		if ( fps <= 0 ) return;
		if ( unlinked > 15 ) { fps = 0; return; }  // (whoever asked for it is gone; a dropped connection is back sooner)
		var scene = Game.IsPlaying ? Game.ActiveScene : null;
		if ( !scene.IsValid() ) { fps = 0; return; }
		due = Math.Max( due + 1 / fps, RealTime.NowDouble - 1 / fps );  // (a slow frame is made up for by the next, a stall isn't)
		var wait = due - RealTime.NowDouble;
		if ( wait > 0.002 ) Thread.Sleep( (int)((wait - 0.001) * 1000) );
		while ( RealTime.NowDouble < due ) Thread.SpinWait( 50 );
		_ = Next();
	}

	static async Task Next()
	{
		await (Task)nextFrame.Invoke( null, null );
		if ( fps > 0 ) setDelta.Invoke( null, new object[] { (float)(1 / fps) } );
	}
}
