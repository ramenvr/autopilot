// record and capture: pictures of what the player sees, as JPEG. Rendering is on the main thread (Bitmap needs the GPU's
// answer there); encoding is on a worker, and a frame whose time comes while one is still being encoded is skipped.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;

namespace AutopilotSbox;

public static class Media
{
	static bool recording, busy;
	static double fps;
	static int maxDim, quality;
	static long n, sent;
	static RealTimeUntil next;

	static Bitmap Shoot( int max )
	{
		var cam = World.Scene().Camera;
		if ( !cam.IsValid() ) throw new OpError( "no picture: no camera", 409 );
		float w = MathF.Max( 16, Screen.Width ), h = MathF.Max( 16, Screen.Height ), by = MathF.Min( 1, max / MathF.Max( w, h ) );
		var bitmap = new Bitmap( Math.Max( 16, (int)(w * by) ) & ~1, Math.Max( 16, (int)(h * by) ) & ~1 );
		cam.RenderToBitmap( bitmap );
		return bitmap;
	}

	static double Wall => Math.Round( (DateTime.UtcNow - DateTime.UnixEpoch).TotalSeconds, 3 );

	public static JsonNode Record( JsonObject args )
	{
		switch ( Ops.Str( args, "action" ) )
		{
			case "stop": return new JsonObject { ["recording"] = false, ["frames"] = Stop() };
			case "start":
				fps = Math.Clamp( Ops.Num( args, "fps", 5 ), 0.05, 30 );
				maxDim = (int)Math.Clamp( Ops.Num( args, "max_dim", 960 ), 16, 4096 );
				quality = (int)Math.Clamp( Ops.Num( args, "quality", 75 ), 1, 100 );
				using ( var first = Shoot( maxDim ) )
				{
					(recording, n, sent, next) = (true, 0, 0, 0);
					return new JsonObject { ["recording"] = true, ["width"] = first.Width, ["height"] = first.Height };
				}
			default: throw new OpError( "record wants action start or stop" );
		}
	}

	public static long Stop()
	{
		recording = false;
		return sent;
	}

	public static Func<JsonNode> Capture( JsonObject args )
	{
		var t = Ops.GameTime;
		var q = (int)Math.Clamp( Ops.Num( args, "quality", 90 ), 1, 100 );
		var bitmap = Shoot( (int)Math.Clamp( Ops.Num( args, "max_dim", 1920 ), 16, 4096 ) );
		int w = bitmap.Width, h = bitmap.Height;
		var job = Task.Run( () => { using ( bitmap ) return Convert.ToBase64String( bitmap.ToJpg( q ) ); } );
		return () => job.IsCompleted ? new JsonObject { ["width"] = w, ["height"] = h, ["t"] = t, ["jpeg"] = job.Result } : null;
	}

	public static void Tick()
	{
		if ( !recording || !next || !Game.IsPlaying || Game.IsPaused || !Game.ActiveScene.IsValid() || Game.ActiveScene.IsLoading ) return;
		next = (float)(1 / fps);
		var number = n++;
		if ( busy ) return;
		Bitmap bitmap;
		try { bitmap = Shoot( maxDim ); }
		catch ( OpError ) { return; }  // (no camera yet)
		busy = true;
		var q = quality;
		var frame = new JsonObject { ["type"] = "frame", ["n"] = number, ["t"] = Ops.GameTime, ["wall"] = Wall, ["width"] = bitmap.Width, ["height"] = bitmap.Height };
		_ = Task.Run( () =>
		{
			try
			{
				using ( bitmap ) frame["jpeg"] = Convert.ToBase64String( bitmap.ToJpg( q ) );
				AutopilotLink.Send( frame );
				sent++;
			}
			finally { busy = false; }
		} );
	}
}
