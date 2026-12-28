// A second player: s&box's own second copy of the game (LocalInstances), which joins the editor's session. It runs no
// editor code, so nobody plays it: it is there to join, stand about and leave (the `players` op).

using Editor;
using Sandbox;
using Sandbox.Network;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

public static class Players
{
	class Copy { public int Pid; public DateTime Started; public Guid Id; }

	const float JoinSeconds = 150, SettleSeconds = 2;
	static readonly List<Copy> copies = new();
	static LobbyPrivacy? privacy;  // (the person's own setting, while ours is a private lobby)
	static RealTimeSince linked;

	public static JsonNode Handle( JsonObject args, out Func<JsonNode> later, ref float seconds )
	{
		later = null;
		switch ( Ops.Str( args, "action", "status" ) )
		{
			case "status": return Status();
			case "join": World.Scene(); later = Join(); seconds = JoinSeconds + 10; return null;
			case "leave": World.Scene(); later = Leave(); return null;
			case var other: throw new OpError( $"unknown players action {other} (status, join, leave)" );
		}
	}

	static JsonObject Status() => new() { ["players"] = new JsonArray( (Networking.IsActive ? Connection.All : Enumerable.Empty<Connection>()).Select( c => (JsonNode)Tell( c ) ).ToArray() ) };

	static JsonObject Tell( Connection c ) => new()
	{
		["id"] = c.Id.ToString(), ["name"] = c.Name, ["host"] = c.IsHost, ["here"] = c == Connection.Local, ["ready"] = c.IsActive,
		["objects"] = new JsonArray( Owned( c.Id ).Select( g => (JsonNode)World.PathOf( g ) ).ToArray() ),
	};

	/// <summary>What a player brought into the game: the networked objects it owns.</summary>
	static GameObject[] Owned( Guid id ) => Game.ActiveScene.GetAllObjects( false ).Where( g => g.Network.Active && g.Network.RootGameObject == g && g.Network.OwnerId == id ).ToArray();

	static Func<JsonNode> Join()
	{
		if ( Networking.IsActive && !Networking.IsHost ) throw new OpError( "the game is a client of another one: only its host can be joined" );
		var opened = false;
		if ( !Networking.IsActive )
		{
			privacy ??= EditorUtility.Network.HostPrivacy;
			EditorUtility.Network.HostPrivacy = LobbyPrivacy.Private;  // (nobody else comes in)
			EditorUtility.Network.StartHosting();
			opened = true;
		}
		Copy copy = null;
		HashSet<Guid> before = null;
		RealTimeSince asked = 0, joined = 0;
		return () =>
		{
			if ( copy is null )
			{
				if ( !EditorUtility.Network.Hosting ) return asked > 20 ? throw new OpError( "the game couldn't be hosted for others to join" ) : null;
				before = Connection.All.Select( c => c.Id ).ToHashSet();
				copy = new Copy { Pid = LocalInstances.Spawn( true ) };
				using ( var p = Process.GetProcessById( copy.Pid ) ) copy.Started = p.StartTime;
				copies.Add( copy );
				asked = 0;
			}
			var there = Connection.All.FirstOrDefault( c => !before.Contains( c.Id ) && c.IsActive );
			if ( there is null )
			{
				joined = 0;
				if ( !Running( copy ) ) { copies.Remove( copy ); throw new OpError( "the second copy of the game ended before it joined (its log is in s&box's logs folder)" ); }
				if ( asked > JoinSeconds ) { End( copy ); throw new OpError( $"the second copy of the game didn't join in {JoinSeconds:0} s" ); }
				return null;
			}
			copy.Id = there.Id;
			if ( joined < SettleSeconds ) return null;  // (the game's own spawning comes after)
			var o = Tell( there );
			o["seconds"] = Math.Round( asked - joined, 1 );
			o["opened_lobby"] = opened;
			if ( Scores.OnWorkshop ) o["note"] = "the second copy's own scores and achievements aren't held back: only this game's are";
			return o;
		};
	}

	static Func<JsonNode> Leave()
	{
		var copy = copies.LastOrDefault( c => c.Id != default ) ?? throw new OpError( "no second player is here (players action=join)" );
		var had = Owned( copy.Id );
		var names = had.ToDictionary( g => g, World.PathOf );
		End( copy );
		RealTimeSince asked = 0, gone = 0;
		var left = false;
		return () =>
		{
			if ( !left && Connection.All.Any( c => c.Id == copy.Id ) ) return asked > 40 ? throw new OpError( "the player's program has ended, but the game still has it as a player" ) : null;
			if ( !left ) (left, gone) = (true, 0);
			if ( gone < SettleSeconds ) return null;
			return new JsonObject
			{
				["left"] = copy.Id.ToString(), ["seconds"] = Math.Round( asked - gone, 1 ),
				["left_behind"] = new JsonArray( had.Where( g => g.IsValid() ).Select( g => (JsonNode)names[g] ).ToArray() ),
			};
		};
	}

	/// <summary>Whether it goes on, and is ours: a process id can be another program's by now.</summary>
	static bool Running( Copy copy )
	{
		try
		{
			using var p = Process.GetProcessById( copy.Pid );
			return !p.HasExited && p.StartTime == copy.Started;
		}
		catch ( Exception ) { return false; }
	}

	static void End( Copy copy )
	{
		copies.Remove( copy );
		if ( !Running( copy ) ) return;
		try { using var p = Process.GetProcessById( copy.Pid ); p.Kill(); }
		catch ( Exception e ) { Log.Warning( $"[Autopilot] The second copy of the game couldn't be closed: {e.Message}" ); }
	}

	/// <summary>They go with the play they joined, and when Autopilot has been gone a while.</summary>
	public static void Tick( bool connected )
	{
		if ( connected ) linked = 0;
		if ( !Game.IsPlaying || linked > 20 ) EndAll();
	}

	public static void EndAll()
	{
		foreach ( var copy in copies.ToArray() ) End( copy );
		if ( Game.IsPlaying || privacy is not { } own ) return;
		EditorUtility.Network.HostPrivacy = own;
		privacy = null;
	}
}
