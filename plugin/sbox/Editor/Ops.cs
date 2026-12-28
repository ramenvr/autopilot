// The brain's requests. Not answered: the codex ops (plugin/sbox/README.md).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Input = Sandbox.Input;

namespace AutopilotSbox;

public static class Ops
{
	/// <summary>The playing scene's own clock (the editor's frames run on another).</summary>
	public static double GameTime
	{
		get
		{
			if ( !Game.IsPlaying || !Game.ActiveScene.IsValid() ) return 0;
			using ( Game.ActiveScene.Push() ) return Math.Round( Time.Now, 3 );
		}
	}

	public static string Str( JsonObject a, string k, string or = "" ) => a[k] is JsonValue v && v.TryGetValue<string>( out var s ) ? s : or;
	public static double Num( JsonObject a, string k, double or ) => a[k] is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number ? (double)v : or;
	public static bool Bool( JsonObject a, string k, bool or ) => a[k] is JsonValue v && v.TryGetValue<bool>( out var b ) ? b : or;
	public static bool Bool( JsonObject a, string k ) => a[k] is JsonValue v && v.TryGetValue<bool>( out var b ) && b;

	public static JsonNode Handle( string op, JsonObject args, out Func<JsonNode> later, out float seconds )
	{
		later = null;
		seconds = 60;
		if ( Game.IsPlaying && op is ("move" or "key" or "input" or "ui_act" or "pointer" or "rc") ) Scores.Hold();
		switch ( op )
		{
			case "ping": return new JsonObject { ["game_time"] = GameTime, ["wall_time"] = Math.Round( (DateTime.UtcNow - DateTime.UnixEpoch).TotalSeconds, 3 ) };
			case "move":
				World.Scene();
				later = Hands.Move( args, out seconds );
				return null;
			case "timestep": return Step.Set( args );
			case "levels": return Levels();
			case "watch":
				if ( args["objects"] is JsonArray { Count: > 0 } ) World.Scene();
				later = Watch.Start( args, out seconds );
				return null;
			case "pointer": return Pointer( args );
			case "detectors": Detectors.Configure( args ); return null;
			case "record": return Media.Record( args );
			case "capture": later = Media.Capture( args ); return null;
			case "context":
				if ( args.ContainsKey( "player" ) ) Body.Choose( Str( args, "player" ) );
				return Context();
			case "session": return Session( args, out later );
			case "pause":
				if ( Networked() == "client" ) return new JsonObject { ["paused"] = false, ["why"] = "the game's server runs in another process: it can't be paused from here" };
				Game.IsPaused = Bool( args, "paused" ); return new JsonObject { ["paused"] = Game.IsPaused };
			case "key":
				World.Scene();
				Hands.Key( Str( args, "key" ), Str( args, "mode", "press" ), Num( args, "value", 1 ), Num( args, "seconds", 0 ), Num( args, "lease", 0 ) );
				return null;
			case "input":
				World.Scene();
				var key = Hands.KeyOf( Str( args, "action" ).TrimStart( '/' ) ) ?? Hands.PadKeyOf( Str( args, "action" ).TrimStart( '/' ) ) ?? throw new OpError( $"No input action {Str( args, "action" )} with a key" );
				Hands.Key( key, Str( args, "mode", "press" ), 1, 0, 0 );
				return null;
			case "find": return Find( args );
			case "transforms": return Transforms( args );
			case "pose": return Pose();
			case "movement": return Movement();
			case "trace": return Trace( args );
			case "view": return View( args );
			case "scores": return Scores.Answer();
			case "players": return Players.Handle( args, out later, ref seconds );
			case "code": return Code();
			case "screen": return new JsonObject { ["texts"] = Ui.Texts() };
			case "ui": return Ui.List();
			case "ui_act" when Str( args, "action" ) == "drag": later = Ui.Drag( args ); return null;
			case "ui_act": return Ui.Act( args );
			case "rc":
				var body = args["body"] as JsonObject ?? throw new OpError( "rc needs a body" );
				return Str( args, "verb" ) switch
				{
					"property" => World.Property( body ),
					"call" => World.Call( body ),
					"describe" => World.Describe( body ),
					var verb => throw new OpError( $"unknown rc verb {verb}" ),
				};
			default: throw new OpError( $"unknown op {op}" );
		}
	}

	/// <summary>The project's code as s&amp;box last compiled it: whether it still is at it, and what was wrong.</summary>
	static JsonNode Code()
	{
		var state = Editor.Mcp.EditorTools.CompileStatus();
		return new JsonObject
		{
			["building"] = state.IsBuilding || state.Compilers.Any( c => c.IsBuilding || c.NeedsBuild ),
			["errors"] = new JsonArray( state.Compilers.Where( c => c.Success == false ).SelectMany( c => c.Diagnostics ).Where( d => d.Severity == "Error" ).Take( 10 )
				.Select( d => (JsonNode)$"{System.IO.Path.GetFileName( d.File )}:{d.Line}: {d.Message}" ).ToArray() ),
		};
	}

	// -- the player -------------------------------------------------------------------------------------------

	static JsonNode Context()
	{
		var player = Body.Find();
		var scene = Game.IsPlaying ? Game.ActiveScene : null;
		return new JsonObject
		{
			["world"] = scene?.Source?.ResourcePath ?? "", ["character"] = player is null ? "" : World.PathOf( player.Go ),
			["controller"] = player?.Controller is null ? "" : (string)World.ToJson( player.Controller ), ["input_subsystem"] = "",
			["camera_manager"] = scene?.Camera is { } cam ? World.PathOf( cam.GameObject ) : "",
			["game_name"] = Project.Current.Config.Title, ["host"] = "editor", ["engine"] = "sbox", ["engine_version"] = Sandbox.Application.Version,
			["project_dir"] = Project.Current.GetRootPath(), ["session_running"] = Game.IsPlaying, ["paused"] = Game.IsPlaying && Game.IsPaused, ["game_time"] = GameTime,
			["controls"] = new JsonArray( Input.GetActions().Select( a => (JsonNode)new JsonObject { ["name"] = a.Name, ["action"] = a.Name, ["keys"] = new JsonArray( new[] { Hands.KeyOf( a.Name ) ?? a.KeyboardCode, Hands.PadKeyOf( a.Name ) }.Where( k => !string.IsNullOrEmpty( k ) ).Select( k => (JsonNode)k ).ToArray() ) } ).ToArray() ),
			["net"] = Net(), ["player_chosen"] = Body.Chosen ?? "",
			["input"] = new JsonObject { ["keys"] = true, ["gamepad"] = true }, ["rendering"] = true,
		};
	}

	static string Networked() => !Networking.IsActive ? "standalone" : Networking.IsDedicatedServer ? "dedicated_server" : Networking.IsHost ? "listen_server" : "client";

	/// <summary>How the game is networked, as the other plugins say it.</summary>
	static JsonObject Net()
	{
		var o = new JsonObject { ["mode"] = Networked() };
		if ( Networking.IsActive ) o["clients"] = Networking.IsHost ? Math.Max( 0, Connection.All.Count - (Networking.IsDedicatedServer ? 0 : 1) ) : 1;
		if ( Networked() == "client" ) o["server_world"] = "";
		return o;
	}

	static JsonNode Session( JsonObject args, out Func<JsonNode> later )
	{
		later = null;
		var action = Str( args, "action", "status" );
		if ( action == "status" ) return new JsonObject { ["running"] = Game.IsPlaying, ["loading"] = false };
		if ( action is not ("start" or "stop" or "restart") ) throw new OpError( $"unknown session action {action}" );
		if ( action == "start" && Game.IsPlaying ) return new JsonObject { ["running"] = true };
		var map = Str( args, "map" );
		var scene = map == "" ? null : SceneFile( map );
		Hands.ReleaseAll();
		Step.Off();
		if ( Game.IsPlaying ) EditorScene.Stop();
		Players.EndAll();
		if ( action != "stop" ) Scores.Begin();
		if ( action == "stop" ) return new JsonObject { ["running"] = false };
		// (a frame or two between the two, for the editor to close the old session)
		RealTimeUntil play = 0.25f;
		var asked = false;
		later = () =>
		{
			if ( !asked && play ) { asked = true; Play( scene ); }
			if ( !asked || !Game.IsPlaying || !Game.ActiveScene.IsValid() || Game.ActiveScene.IsLoading ) return null;
			// (the scene plays empty for a frame or more before its load starts: it has its source once loaded; one never saved has none)
			return Game.ActiveScene.Source is not null || play.Relative < -5 ? new JsonObject { ["running"] = true } : null;
		};
		return null;
	}

	static IEnumerable<string> SceneFiles() => AssetSystem.All.Where( a => a.AssetType?.FileExtension == "scene" && !a.IsTrivialChild && a.AbsolutePath.Replace( '\\', '/' ).StartsWith( Project.Current.GetAssetsPath().Replace( '\\', '/' ), StringComparison.OrdinalIgnoreCase ) )
		.Select( a => a.RelativePath ).Distinct().OrderBy( p => p, StringComparer.Ordinal );

	/// <summary>A scene of the project by its path, else by its name.</summary>
	static string SceneFile( string map )
	{
		static string Name( string path ) => System.IO.Path.GetFileNameWithoutExtension( path );
		return SceneFiles().FirstOrDefault( l => string.Equals( l, map, StringComparison.OrdinalIgnoreCase ) ) ?? SceneFiles().FirstOrDefault( l => string.Equals( Name( l ), Name( map ), StringComparison.OrdinalIgnoreCase ) )
			?? throw new OpError( $"No scene {map} in the project", 404 );
	}

	public static void OpenScene( string map ) => (SceneEditorSession.CreateFromPath( SceneFile( map ) ) ?? throw new OpError( $"The scene {map} couldn't be opened" )).MakeActive( false );

	static string Open => (SceneEditorSession.Active is { IsPlaying: false } s ? s.Scene?.Source?.ResourcePath : openScene) ?? "";
	static string openScene;

	static SceneEditorSession before, borrowed;  // (the tab that was open, and the one opened to play another scene)

	/// <summary>Plays a scene (null: the one open). s&amp;box plays only what is open in the editor, so another scene opens in
	/// a tab of its own while it plays: GiveBack puts the person's back.</summary>
	static void Play( string scene )
	{
		openScene = Open;
		if ( scene is null || scene == openScene ) { EditorScene.Play( false ); return; }
		var had = SceneEditorSession.All.ToHashSet();
		var active = SceneEditorSession.Active;
		var session = SceneEditorSession.CreateFromPath( scene ) ?? throw new OpError( $"The scene {scene} couldn't be opened" );
		(before, borrowed) = (active, had.Contains( session ) ? null : session);
		EditorScene.Play( false, session );
	}

	/// <summary>Once play has stopped, however it did: the person's tab again, and the one opened for play closed (unless
	/// something was changed in it).</summary>
	public static void GiveBack()
	{
		if ( Game.IsPlaying || before is null ) return;
		var (tab, extra) = (before, borrowed);
		(before, borrowed) = (null, null);
		if ( SceneEditorSession.All.Contains( tab ) ) tab.MakeActive( false );
		if ( extra is not null && SceneEditorSession.All.Contains( extra ) && !extra.HasUnsavedChanges ) extra.Destroy();
	}

	static JsonNode Levels() => new JsonObject
	{
		["levels"] = new JsonArray( SceneFiles().Select( l => (JsonNode)l ).ToArray() ), ["open"] = Open,
		["playing"] = Game.IsPlaying ? Game.ActiveScene?.Source?.ResourcePath ?? "" : "",
	};

	static JsonNode Pointer( JsonObject args )
	{
		var cam = World.Scene().Camera;
		Vector2 at;  // (0 to 1 from the top left)
		if ( args["world"] is JsonObject || Str( args, "object" ) != "" )
		{
			if ( !cam.IsValid() ) throw new OpError( "No camera" );
			var o = Str( args, "object" ) is { Length: > 0 } path ? World.Resolve( path ) ?? throw new OpError( $"Object {path} does not exist", 404 ) : null;
			var point = o is null ? Kit.ToGame( args["world"] ) : World.BoxOf( o as GameObject ?? ((Component)o).GameObject, true ).Center;
			at = cam.PointToScreenNormal( point, out var behind );
			if ( behind ) throw new OpError( "That is behind the camera" );
		}
		else if ( args.ContainsKey( "screen_x" ) || args.ContainsKey( "screen_y" ) ) at = new Vector2( (float)(Num( args, "screen_x", 0 ) + 1) / 2, (float)(1 - Num( args, "screen_y", 0 )) / 2 );
		else throw new OpError( "pointer needs screen_x and screen_y, world or object" );
		float w = Screen.Width, h = Screen.Height;
		Hands.Point( new Vector2( at.x * w, at.y * h ) );
		return new JsonObject
		{
			["screen_x"] = Math.Round( at.x * 2 - 1, 3 ), ["screen_y"] = Math.Round( 1 - at.y * 2, 3 ), ["x"] = Math.Round( at.x * w ), ["y"] = Math.Round( (1 - at.y) * h ),
			["on_screen"] = at.x is >= 0 and <= 1 && at.y is >= 0 and <= 1,
		};
	}

	static JsonNode Pose()
	{
		var p = Body.Need();
		var cam = p.Scene.Camera;
		var turn = cam.IsValid() ? cam.WorldRotation : p.Go.WorldRotation;
		return new JsonObject
		{
			["at"] = Kit.Point( p.Middle ), ["eye"] = Kit.Point( cam.IsValid() ? cam.WorldPosition : p.Middle ), ["yaw"] = Kit.Yaw( turn ), ["pitch"] = Kit.Pitch( turn ),
			["velocity"] = Kit.Point( p.Velocity ), ["on_ground"] = p.OnGround, ["feet"] = Kit.Point( p.Feet ), ["player"] = World.PathOf( p.Go ),
		};
	}

	static JsonNode Movement()
	{
		var p = Body.Need();
		return new JsonObject
		{
			["walk_speed"] = p.WalkSpeed is { } walk ? Kit.Length( walk ) : null, ["jump_z"] = p.JumpSpeed is { } jump ? Kit.Length( jump ) : null,
			["gravity"] = Kit.Length( p.Scene.PhysicsWorld.Gravity.Length ), ["half_height"] = Kit.Length( p.Height * 0.5f ), ["radius"] = Kit.Length( p.Radius ),
			["step"] = Kit.Length( p.Step ), ["max_slope"] = p.Slope, ["air_control"] = null,
		};
	}

	// -- the level --------------------------------------------------------------------------------------------

	static JsonNode Find( JsonObject args )
	{
		string type = Str( args, "class" ), name = Str( args, "name" );
		var tag = type.StartsWith( "tag:" ) ? type[4..] : null;
		var limit = (int)Num( args, "limit", 10000 );
		var found = World.All();
		if ( tag is not null ) found = found.Where( g => g.Tags.Has( tag ) );
		else if ( type is not ("" or "GameObject") ) found = found.Where( g => World.HasType( g, type ) );
		if ( name != "" ) found = found.Where( g => g.Name.Contains( name, StringComparison.OrdinalIgnoreCase ) );
		return new JsonObject { ["objects"] = new JsonArray( found.Take( limit ).Select( g => (JsonNode)World.PathOf( g ) ).ToArray() ) };
	}

	static JsonNode Transforms( JsonObject args )
	{
		var all = new JsonObject();
		var player = Body.Find();
		foreach ( var o in args["objects"] as JsonArray ?? new JsonArray() )
		{
			var path = (string)o;
			var r = World.Resolve( path );
			var go = r as GameObject ?? (r as Component)?.GameObject;
			if ( go is null ) { all[path] = null; continue; }
			var box = World.BoxOf( go, Bool( args, "visual" ) );
			var p = go == player?.Go ? player : null;
			all[path] = new JsonObject
			{
				["location"] = Kit.Point( p is null ? go.WorldPosition : p.Middle ), ["rotation"] = Kit.Rotation( go.WorldRotation ),
				["velocity"] = Kit.Point( p?.Velocity ?? go.Components.Get<Rigidbody>()?.Velocity ?? default ),
				["center"] = Kit.Point( box.Center ), ["extent"] = Kit.Size( box.Extents ), ["active"] = go.Active,
			};
		}
		return new JsonObject { ["objects"] = all };
	}

	static SceneTrace Tracer( Body p ) => p?.Trace() ?? Game.ActiveScene.Trace;

	static JsonNode Trace( JsonObject args )
	{
		World.Scene();
		if ( args["start"] is not JsonObject s || args["end"] is not JsonObject e ) throw new OpError( "trace needs a start and an end ({\"X\", \"Y\", \"Z\"})" );
		Vector3 start = Kit.ToGame( s ), end = Kit.ToGame( e );
		var radius = (float)Num( args, "radius", 0 ) / Kit.Cm;
		var sight = Str( args, "channel" ) == "sight";
		var p = Body.Find();
		var t = Tracer( p ).Ray( start, end );
		if ( radius > 0 ) t = t.Radius( radius );
		if ( !sight && p is not null ) t = t.WithCollisionRules( p.Go.Tags );
		var h = t.Run();
		return new JsonObject
		{
			["channel"] = sight ? "sight" : "body",
			["hit"] = !h.Hit ? null : new JsonObject
			{
				["location"] = Kit.Point( h.EndPosition ), ["point"] = Kit.Point( h.HitPosition ), ["normal"] = Kit.Direction( h.Normal ), ["distance"] = Kit.Length( h.Distance ),
				["actor"] = World.PathOf( h.GameObject ), ["name"] = h.GameObject?.Name, ["component"] = h.Collider?.GetType().Name, ["inside"] = h.StartedSolid,
			},
		};
	}

	// -- what the player sees --------------------------------------------------------------------------------

	static JsonNode View( JsonObject args )
	{
		var scene = World.Scene();
		var cam = scene.Camera;
		if ( !cam.IsValid() ) throw new OpError( "No camera" );
		var player = Body.Find();
		var far = (float)Num( args, "max_distance", 5000 ) / Kit.Cm;
		var only = (args["only"] as JsonArray)?.Select( o => (string)o ).ToHashSet();
		var eye = cam.WorldPosition;
		var feet = player?.Feet.z ?? eye.z;
		var standing = player?.Ground;
		var (held, inHand) = only is null ? Looks.Held( player, cam ) : (new JsonArray(), new HashSet<GameObject>());
		var boxes = new Dictionary<GameObject, BBox>();
		void Take( GameObject go, BBox bounds )
		{
			if ( player?.Owns( go ) == true || inHand.Contains( go ) ) return;
			var thing = World.ThingOf( go );
			if ( only is not null && !only.Contains( World.NameOf( thing ) ) && !only.Contains( World.PathOf( thing ) ) ) return;
			boxes[thing] = boxes.TryGetValue( thing, out var b ) ? b.AddBBox( bounds ) : bounds;
		}
		foreach ( var r in scene.GetAllComponents<ModelRenderer>() ) Take( r.GameObject, r.Bounds );
		// (words in the world: a sign with no model of its own is a thing too)
		foreach ( var t in scene.GetAllComponents<TextRenderer>() ) Take( t.GameObject, BBox.FromPositionAndSize( t.WorldPosition, 8 ) );
		foreach ( var p in scene.GetAllComponents<Sandbox.WorldPanel>() ) Take( p.GameObject, BBox.FromPositionAndSize( p.WorldPosition, 8 ) );
		var aim = Tracer( player ).Ray( eye, eye + cam.WorldRotation.Forward * far ).Run();
		var crosshair = aim.Hit && aim.GameObject.IsValid() ? World.ThingOf( aim.GameObject ) : null;
		var near = aim.Hit ? aim.Distance : far;
		foreach ( var (thing, box) in boxes )  // (what a ray passes through, a pickup's trigger, by its drawn box)
			if ( !box.Contains( eye ) && box.Trace( new Ray( eye, cam.WorldRotation.Forward ), near, out var d ) && d < near ) { near = d; crosshair = thing; }
		var visible = new List<(float Distance, JsonObject Item)>();
		foreach ( var (thing, box) in boxes )
		{
			var distance = box.ClosestPoint( eye ).Distance( eye );
			if ( distance > far || (only is null && thing == standing) ) continue;
			// (the ground itself: wider than 40 m and flat)
			if ( only is null && MathF.Max( box.Size.x, box.Size.y ) * Kit.Cm > 4000 && box.Size.z * Kit.Cm < 1000 ) continue;
			if ( OnScreen( cam, box, eye ) is not { } at || !InSight( player, eye, thing, box ) ) continue;
			var (look, words) = (Looks.Of( thing ), Ui.WordsOn( thing ));
			if ( words.Count > 0 ) look["texts"] = new JsonArray( words.Select( w => (JsonNode)w ).ToArray() );
			visible.Add( (distance, new JsonObject
			{
				["name"] = World.NameOf( thing ), ["path"] = World.PathOf( thing ), ["class"] = thing.Components.GetAll().Select( c => c.GetType() ).OrderByDescending( t => t.Assembly != typeof( Component ).Assembly ).FirstOrDefault()?.Name ?? "GameObject",
				["center"] = Kit.Point( box.Center ), ["size"] = Kit.Size( box.Size ), ["yaw"] = Kit.Yaw( thing.WorldRotation ), ["distance"] = Kit.Length( distance ),
				["screen_x"] = Math.Round( at.x * 2 - 1, 3 ), ["screen_y"] = Math.Round( 1 - at.y * 2, 3 ),
				["top_above_feet"] = Kit.Length( box.Maxs.z - feet ), ["bottom_above_feet"] = Kit.Length( box.Mins.z - feet ), ["crosshair_on"] = thing == crosshair,
				["look"] = look.Count > 0 ? look : null, ["label"] = words.FirstOrDefault(),
			}) );
			var item = visible[^1].Item;
			var middle = cam.PointToScreenNormal( box.Center, out var behind );
			if ( behind || middle.x is < 0 or > 1 || middle.y is < 0 or > 1 ) item["partly_in_view"] = true;
			var (pitch, roll) = (Kit.Pitch( thing.WorldRotation ), thing.WorldRotation.Roll());
			if ( Math.Abs( pitch ) >= 1 || MathF.Abs( roll ) >= 1 ) item["tilt"] = new JsonObject { ["pitch"] = Math.Round( pitch ), ["roll"] = Math.Round( roll ) };
			if ( thing.Components.Get<Rigidbody>( FindMode.EnabledInSelfAndDescendants )?.Velocity.Length is { } speed && speed > 1 ) item["speed"] = Kit.Length( speed );
			if ( player is not null ) item["blocks_player"] = thing.Components.GetAll<Collider>( FindMode.EnabledInSelfAndDescendants ).Any( c => !c.IsTrigger );
			foreach ( var none in new[] { "look", "label" } ) if ( visible[^1].Item[none] is null ) visible[^1].Item.Remove( none );
		}
		var body = new JsonObject();
		if ( player is not null )
		{
			body["location"] = Kit.Point( player.Middle );
			body["velocity"] = Kit.Point( player.Velocity );
			body["feet_z"] = Kit.Length( feet );
			body["on_ground"] = player.OnGround;
			body["falling"] = player.Physical && !player.OnGround && player.Velocity.z < -2;
			if ( Looks.Touching( player ) is { Count: > 0 } touching ) body["touching"] = touching;
			if ( Looks.Overhead( player, (float)Num( args, "overhead_reach", 2000 ) / Kit.Cm ) is { } above ) body["overhead"] = above;
			if ( standing.IsValid() ) body["standing_on"] = World.NameOf( World.ThingOf( standing ) );
			if ( Bool( args, "openings" ) || Bool( args, "ways_up" ) )
			{
				var space = new Space( player, cam, (float)Math.Max( 100, Num( args, "openings_reach", 3000 ) ) / Kit.Cm );
				if ( Bool( args, "openings" ) ) (body["openings"], body["free"]) = (space.Openings(), space.Free());
				if ( Bool( args, "ways_up" ) ) body["ways_up"] = space.WaysUp();
			}
			if ( Bool( args, "sonar" ) )
			{
				var sonar = Sonar( player, args, cam.WorldRotation.Yaw() );
				sonar["point_blank"] = new Probe( player ).PointBlank( -cam.WorldRotation.Yaw() );
				body["sonar"] = sonar;
			}
		}
		return new JsonObject
		{
			["visible"] = new JsonArray( visible.OrderBy( v => v.Distance ).Take( (int)Num( args, "max_count", 24 ) ).Select( v => (JsonNode)v.Item ).ToArray() ),
			["camera"] = new JsonObject { ["location"] = Kit.Point( eye ), ["rotation"] = Kit.Rotation( cam.WorldRotation ), ["fov"] = cam.FieldOfView },
			["body"] = body, ["held"] = held, ["omitted"] = player is null ? new JsonArray( "openings", "ways_up", "point_blank" ) : new JsonArray(),
		};
	}

	/// <summary>Where a box shows on screen (0 to 1 each way): its middle, else the first of its points that does.</summary>
	static Vector2? OnScreen( CameraComponent cam, BBox box, Vector3 eye )
	{
		foreach ( var p in box.Corners.Prepend( box.ClosestPoint( eye + cam.WorldRotation.Forward * 40 ) ).Prepend( box.Center ) )
		{
			var at = cam.PointToScreenNormal( p, out var behind );
			if ( !behind && at.x is >= 0 and <= 1 && at.y is >= 0 and <= 1 ) return at;
		}
		return null;
	}

	static bool InSight( Body player, Vector3 eye, GameObject thing, BBox box )
	{
		var inner = new BBox( box.Center - box.Extents * 0.8f, box.Center + box.Extents * 0.8f );
		foreach ( var p in inner.Corners.Prepend( box.Center ) )
		{
			var h = Tracer( player ).Ray( eye, p ).Run();
			if ( !h.Hit || (h.GameObject.IsValid() && World.ThingOf( h.GameObject ) == thing) ) return true;
		}
		return false;
	}

	/// <summary>How far the player's body could walk each way (as the other plugins' sonar): its own box swept a step
	/// above the floor, and rays down for the floor under it.</summary>
	static JsonNode Sonar( Body p, JsonObject args, float viewYaw )
	{
		const float seg = 20;
		float reach = (float)Math.Clamp( Num( args, "sonar_reach", 1500 ), 50, 5000 ) / Kit.Cm, step = p.Step, slope = p.Slope;
		var r = p.Radius * 0.9f;
		var shape = new BBox( new Vector3( -r, -r, step ), new Vector3( r, r, p.Height ) );
		var turns = (args["sonar_turns"] as JsonArray)?.Select( t => (double)t ).Take( 16 ).ToArray() ?? new double[] { 0, -30, 30, -60, 60, -90, 90, 180 };
		var ways = new JsonArray();
		foreach ( var turn in turns )
		{
			var dir = Rotation.FromYaw( viewYaw - (float)turn ).Forward;
			var at = p.Feet;
			var gone = 0f;
			var way = new JsonObject { ["turn"] = Math.Round( turn, 1 ), ["by"] = "reach" };
			for ( var i = 0; i < 128 && gone < reach - 0.1f; i++ )
			{
				var len = MathF.Min( seg, reach - gone );
				var hit = Tracer( p ).Box( shape, at, at + dir * len ).WithCollisionRules( p.Go.Tags ).Run();
				if ( hit.Hit && !hit.StartedSolid )
				{
					if ( Vector3.GetAngle( hit.Normal, Vector3.Up ) <= slope ) { at += Vector3.Up * 10; continue; }  // (floor rising)
					gone += hit.Distance;
					way["by"] = "wall";
					way["thing"] = hit.GameObject.IsValid() ? World.NameOf( World.ThingOf( hit.GameObject ) ) : "";
					way["normal"] = Kit.Direction( hit.Normal.WithZ( 0 ).Normal );
					break;
				}
				var next = at + dir * len;
				var floor = Tracer( p ).Ray( next + Vector3.Up * step, next + Vector3.Down * 1200 ).WithCollisionRules( p.Go.Tags ).Run();
				if ( !floor.Hit || at.z - floor.HitPosition.z > step * 2 )
				{
					way["by"] = "drop";
					way["drop"] = floor.Hit ? Kit.Length( at.z - floor.HitPosition.z ) : null;
					break;
				}
				if ( Vector3.GetAngle( floor.Normal, Vector3.Up ) > slope + 1 ) { way["by"] = "steep"; break; }
				at = next.WithZ( floor.HitPosition.z );
				gone += len;
			}
			way["clear"] = Kit.Length( gone );
			if ( MathF.Abs( at.z - p.Feet.z ) > step / 4 ) way["rise"] = Kit.Length( at.z - p.Feet.z );
			ways.Add( way );
		}
		return new JsonObject { ["ways"] = ways, ["reach"] = Kit.Length( reach ) };
	}
}
