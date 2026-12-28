// Autopilot for s&box: the link to the brain and the requests it answers (autopilot/bridge.py). Runs in the
// s&box editor (a project's Editor/ code), where it can reach the game playing in the editor.

using Editor;
using Sandbox;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace AutopilotSbox;

public class OpError : Exception
{
	public int Status;
	public OpError( string message, int status = 400 ) : base( message ) => Status = status;
}

public static class AutopilotLink
{
	static readonly ConcurrentQueue<JsonObject> incoming = new();
	static readonly SemaphoreSlim sending = new( 1 );
	static ClientWebSocket socket;
	static bool connecting;
	static RealTimeSince sinceTry = 100, sinceBeat;
	static int frames;
	static JsonArray events = new();
	static readonly List<Waiting> waiting = new();

	/// <summary>An answer that comes in a later frame: Poll returns it once it is there (null: not yet).</summary>
	class Waiting
	{
		public long Id;
		public Func<JsonNode> Poll;
		public RealTimeUntil Deadline;
	}

	/// <summary>s&amp;box reloads code on every save, statics kept: what the old code was awaiting never comes back to the
	/// new, so the link starts afresh. Closed with 1012 the brain keeps the session, and the run goes on once back.</summary>
	[EditorEvent.Hotload]
	public static void Reloaded()
	{
		try { socket?.CloseOutputAsync( (WebSocketCloseStatus)1012, "code reload", CancellationToken.None ).Wait( 500 ); }
		catch ( Exception ) { }  // (closed already)
		socket = null;
		connecting = false;
		waiting.Clear();
		incoming.Clear();
		Hands.LostLink = true;
		Media.Stop();
		Detectors.Listen( false );
		Scores.Reloaded();
		Run.Disconnected();
	}

	/// <summary>Something the brain is told without asking: sent with the frame's others.</summary>
	public static void Event( JsonObject e )
	{
		e["t"] = Ops.GameTime;
		if ( socket is not null && events.Count < 1000 ) events.Add( e );
	}

	[EditorEvent.Frame]
	public static void Frame()
	{
		if ( socket is { State: not WebSocketState.Open } ) socket = null;
		if ( socket is null && (!connecting || sinceTry > 10) && sinceTry > 2 && (!Launched.Here || Launched.Ready()) )
		{
			sinceTry = 0;
			_ = Connect();
		}
		if ( socket is null && Run.Welcomed ) { Run.Disconnected(); Media.Stop(); }
		Detectors.Listen( true );
		Launched.Tick();
		Service.Tick();
		Ops.GiveBack();
		Scores.Tick();
		Players.Tick( socket is not null );
		Hands.Tick();
		Step.Tick( socket is not null );
		using ( Game.ActiveScene?.Push() )
		{
			Detectors.Tick();
			Media.Tick();
		}
		frames++;
		if ( sinceBeat > 1 )
		{
			Event( new JsonObject { ["kind"] = "heartbeat", ["fps"] = Math.Round( frames / Math.Max( sinceBeat, 0.001f ) ), ["paused"] = Game.IsPlaying && Game.IsPaused } );
			(sinceBeat, frames) = (0, 0);
		}
		if ( events.Count > 0 )
		{
			Send( new JsonObject { ["type"] = "events", ["events"] = events, ["t"] = Ops.GameTime } );
			events = new();
		}
		for ( var i = waiting.Count - 1; i >= 0; i-- )
		{
			var w = waiting[i];
			try
			{
				JsonNode got;
				using ( Game.ActiveScene?.Push() ) got = w.Poll();
				if ( got is null && !w.Deadline ) continue;
				if ( got is null ) Fail( w.Id, "timed out in the game", 504 );
				else Respond( w.Id, got );
			}
			catch ( OpError e ) { Fail( w.Id, e.Message, e.Status ); }
			catch ( Exception e ) { Fail( w.Id, e.Message, 500 ); }
			waiting.RemoveAt( i );
		}
		while ( incoming.TryDequeue( out var frame ) )
		{
			if ( (string)frame["type"] != "request" ) { Run.Handle( frame ); continue; }
			var id = (long)frame["id"];
			try
			{
				using ( Game.ActiveScene?.Push() )
				{
					var result = Ops.Handle( (string)frame["op"], frame["args"] as JsonObject ?? new JsonObject(), out var later, out var seconds );
					if ( later is null ) Respond( id, result );
					else waiting.Add( new Waiting { Id = id, Poll = later, Deadline = seconds } );
				}
			}
			catch ( OpError e ) { Fail( id, e.Message, e.Status ); }
			catch ( Exception e )
			{
				Log.Warning( $"[Autopilot] {frame["op"]} {frame["args"]?.ToJsonString()}: {e}" );
				Fail( id, $"{e.GetType().Name}: {(e.InnerException ?? e).Message}" );
			}
		}
	}

	static async Task Connect()
	{
		connecting = true;
		var ws = new ClientWebSocket();
		try
		{
			await ws.ConnectAsync( new Uri( Service.Url() ), CancellationToken.None );
			socket = ws;
			var hello = new JsonObject
			{
				["type"] = "hello", ["protocol"] = 1, ["plugin_version"] = "0.1.0", ["engine"] = "sbox",
				["engine_version"] = Sandbox.Application.Version, ["project"] = Project.Current.Config.Title, ["host"] = "editor",
				["input"] = new JsonObject { ["keys"] = true }, ["features"] = new JsonArray( "timed_hold", "trace", "pointer", "levels", "media" ), ["share"] = Run.Shares, ["inspect"] = true,
			};
			if ( Run.Session != "" ) hello["resume"] = Run.Session;
			if ( Launched.Run is { } run ) hello["run"] = run;
			Send( hello );
			Log.Info( "[Autopilot] Connected" );
			_ = Read( ws );
		}
		catch ( Exception ) { ws.Dispose(); }  // (no brain running: tried again shortly)
		finally { connecting = false; }
	}

	static async Task Read( ClientWebSocket ws )
	{
		var buffer = new byte[64 * 1024];
		try
		{
			while ( ws.State == WebSocketState.Open )
			{
				using var message = new MemoryStream();
				WebSocketReceiveResult got;
				do
				{
					got = await ws.ReceiveAsync( buffer, CancellationToken.None );
					message.Write( buffer, 0, got.Count );
				} while ( !got.EndOfMessage );
				if ( got.MessageType == WebSocketMessageType.Close ) break;
				if ( JsonNode.Parse( message.ToArray() ) is JsonObject frame ) incoming.Enqueue( frame );
			}
		}
		catch ( Exception ) { }  // (the brain went away)
		if ( socket == ws ) socket = null;
		ws.Dispose();
		Hands.LostLink = true;
	}

	static void Respond( long id, JsonNode result ) => Send( new JsonObject
	{
		["type"] = "response", ["id"] = id, ["ok"] = true, ["result"] = result ?? new JsonObject(), ["t"] = Ops.GameTime,
	} );

	static void Fail( long id, string error, int status = 400 ) => Send( new JsonObject
	{
		["type"] = "response", ["id"] = id, ["ok"] = false, ["status"] = status, ["error"] = error, ["t"] = Ops.GameTime,
	} );

	public static async void Send( JsonObject frame )
	{
		var ws = socket;
		if ( ws is null ) return;
		var bytes = Encoding.UTF8.GetBytes( frame.ToJsonString() );
		await sending.WaitAsync();
		try { await ws.SendAsync( bytes, WebSocketMessageType.Text, true, CancellationToken.None ); }
		catch ( Exception ) { }  // (Read notices the closed socket)
		finally { sending.Release(); }
	}
}
