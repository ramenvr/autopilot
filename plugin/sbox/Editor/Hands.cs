// The player's hands: keys and mouse buttons go into the engine's own input router, where the editor's window sends the
// real ones, so bindings, Input.Pressed and the UI see them whether or not the editor has focus. Looking around is given
// to the game as Input.AnalogLook just before its update: the engine zeroes mouse look while its window hasn't captured
// the mouse. The router isn't public API: an engine update may move it (TryBind says so in one place).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using Input = Sandbox.Input;

namespace AutopilotSbox;

public static class Hands
{
	const BindingFlags Any = BindingFlags.Static | BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
	const float TapSeconds = 0.06f;  // (a few physics ticks: a press read in OnFixedUpdate isn't missed)

	class Held { public double Until, Value = 1; public RealTimeSince Renewed; public float Lease; }

	static readonly Dictionary<string, Held> held = new();
	static MethodInfo onKey, onMouseButton, onMousePosition, addHook, onPadButton, onPadAxis;
	static Scene hooked;
	static IDisposable hook;
	static Vector2 mouse;  // counts to give the game at its next update: right, up
	static Vector2? pointed;  // where the pointer was put: held there a moment, whatever the person's own mouse does
	static RealTimeSince sincePointed;
	public static bool LostLink;

	static readonly Dictionary<string, string> codes = new()
	{
		["SpaceBar"] = "KEY_SPACE", ["LeftShift"] = "KEY_LSHIFT", ["RightShift"] = "KEY_RSHIFT", ["LeftControl"] = "KEY_LCONTROL",
		["RightControl"] = "KEY_RCONTROL", ["LeftAlt"] = "KEY_LALT", ["RightAlt"] = "KEY_RALT", ["Tab"] = "KEY_TAB",
		["Enter"] = "KEY_ENTER", ["Escape"] = "KEY_ESCAPE", ["Up"] = "KEY_UP", ["Down"] = "KEY_DOWN", ["Left"] = "KEY_LEFT",
		["Right"] = "KEY_RIGHT", ["Zero"] = "KEY_0", ["One"] = "KEY_1", ["Two"] = "KEY_2", ["Three"] = "KEY_3", ["Four"] = "KEY_4",
		["Five"] = "KEY_5", ["Six"] = "KEY_6", ["Seven"] = "KEY_7", ["Eight"] = "KEY_8", ["Nine"] = "KEY_9",
		["LeftMouseButton"] = "MouseLeft", ["RightMouseButton"] = "MouseRight", ["MiddleMouseButton"] = "MouseMiddle",
	};

	/// <summary>A binding's key, as the project's input settings name it.</summary>
	static readonly Dictionary<string, string> bound = new( StringComparer.OrdinalIgnoreCase )
	{
		["space"] = "SpaceBar", ["shift"] = "LeftShift", ["ctrl"] = "LeftControl", ["alt"] = "LeftAlt", ["tab"] = "Tab", ["enter"] = "Enter",
		["mouse1"] = "LeftMouseButton", ["mouse2"] = "RightMouseButton", ["mouse3"] = "MiddleMouseButton",
		["0"] = "Zero", ["1"] = "One", ["2"] = "Two", ["3"] = "Three", ["4"] = "Four", ["5"] = "Five", ["6"] = "Six", ["7"] = "Seven", ["8"] = "Eight", ["9"] = "Nine",
	};

	// -- the person's own input ------------------------------------------------------------------------------

	/// <summary>SDL's keys, text, mouse and gamepad events: how the window's own input comes in (Autopilot's doesn't).</summary>
	static readonly uint[] personal = { 0x300, 0x301, 0x302, 0x303, 0x400, 0x401, 0x402, 0x403, 0x650, 0x651, 0x652 };
	static bool shut;
	static MethodInfo hasFocus, focusChange;

	[DllImport( "SDL3", CallingConvention = CallingConvention.Cdecl )]
	static extern void SDL_SetEventEnabled( uint type, [MarshalAs( UnmanagedType.I1 )] bool enabled );

	/// <summary>While a run plays, what the person presses doesn't reach the game: the game's view is told it has no focus
	/// (so it takes no keys, and never captures the mouse), and SDL's input events are off. The editor's own windows,
	/// the panel's Stop among them, get theirs another way.</summary>
	static void KeepOut( bool on )
	{
		if ( on != shut )
		{
			shut = on;
			try { foreach ( var type in personal ) SDL_SetEventEnabled( type, !on ); }
			catch ( Exception e ) when ( e is DllNotFoundException or EntryPointNotFoundException ) { }  // (focus alone, then)
		}
		if ( !on ) return;
		if ( focusChange is null )
		{
			var window = typeof( Input ).Assembly.GetType( "Sandbox.Engine.WindowInput" );
			(hasFocus, focusChange) = (window?.GetMethod( "HasMouseFocus", Any ), window?.GetMethod( "OnEditorGameFocusChange", Any ));
			if ( hasFocus is null || focusChange is null ) return;
		}
		if ( !(bool)hasFocus.Invoke( null, null ) ) return;
		focusChange.Invoke( null, new object[] { IntPtr.Zero, false } );  // (lets go of every key: Autopilot's are pressed again)
		foreach ( var (key, h) in held ) if ( !IsPad( key ) ) Set( key, true );
	}

	static void Bind()
	{
		if ( onKey is not null ) return;
		var router = typeof( Input ).Assembly.GetType( "Sandbox.Engine.InputRouter" );
		addHook = typeof( Scene ).GetMethod( "AddHook", Any );
		onMouseButton = router?.GetMethod( "OnMouseButton", Any );
		onMousePosition = router?.GetMethod( "OnMousePositionChange", Any );
		var key = router?.GetMethod( "OnKey", Any );
		if ( key is null || onMouseButton is null || onMousePosition is null || addHook is null )
			throw new OpError( $"this s&box version ({Sandbox.Application.Version}) takes input another way than Autopilot knows", 501 );
		onKey = key;
	}

	// -- the gamepad -----------------------------------------------------------------------------------------

	const int PadId = 90210;  // (no real pad's: SDL counts up from 1)

	/// <summary>Our names for a pad's buttons (as Unreal's) -> the engine's code, and the name its bindings use.</summary>
	static readonly Dictionary<string, (string Code, string Binding)> padButtons = new()
	{
		["Gamepad_FaceButton_Bottom"] = ("A", "A"), ["Gamepad_FaceButton_Right"] = ("B", "B"), ["Gamepad_FaceButton_Left"] = ("X", "X"), ["Gamepad_FaceButton_Top"] = ("Y", "Y"),
		["Gamepad_Special_Left"] = ("Back", "SwitchLeftMenu"), ["Gamepad_Special_Right"] = ("Start", "SwitchRightMenu"),
		["Gamepad_LeftThumbstick"] = ("LeftAnalogStick", "LeftJoystickButton"), ["Gamepad_RightThumbstick"] = ("RightAnalogStick", "RightJoystickButton"),
		["Gamepad_LeftShoulder"] = ("LeftShoulder", "SwitchLeftBumper"), ["Gamepad_RightShoulder"] = ("RightShoulder", "SwitchRightBumper"),
		["Gamepad_DPad_Up"] = ("DPadUp", "DpadNorth"), ["Gamepad_DPad_Down"] = ("DPadDown", "DpadSouth"), ["Gamepad_DPad_Left"] = ("DPadLeft", "DpadWest"), ["Gamepad_DPad_Right"] = ("DPadRight", "DpadEast"),
	};

	/// <summary>... and its sticks and triggers -> the engine's axis (its up is minus).</summary>
	static readonly Dictionary<string, (string Axis, int Sign)> padAxes = new()
	{
		["Gamepad_LeftX"] = ("LeftX", 1), ["Gamepad_LeftY"] = ("LeftY", -1), ["Gamepad_RightX"] = ("RightX", 1), ["Gamepad_RightY"] = ("RightY", -1),
		["Gamepad_LeftTrigger"] = ("TriggerLeft", 1), ["Gamepad_LeftTriggerAxis"] = ("TriggerLeft", 1), ["Gamepad_RightTrigger"] = ("TriggerRight", 1), ["Gamepad_RightTriggerAxis"] = ("TriggerRight", 1),
	};

	static bool IsPad( string key ) => key.StartsWith( "Gamepad_" );
	static bool padOn;

	static System.Collections.IEnumerable Pads( out object set )
	{
		set = typeof( Input ).Assembly.GetType( "Sandbox.Controller" )?.GetProperty( "All", Any )?.GetValue( null );
		return set as System.Collections.IEnumerable;
	}

	/// <summary>A gamepad of our own, plugged in at its first use and out when play ends: put first, as the engine plays
	/// with the first one there is.</summary>
	static void Plug( bool on )
	{
		if ( on == padOn ) return;
		var router = typeof( Input ).Assembly.GetType( "Sandbox.Engine.InputRouter" );
		var (connect, disconnect) = (router?.GetMethod( "OnGameControllerConnected", Any ), router?.GetMethod( "OnGameControllerDisconnected", Any ));
		(onPadButton, onPadAxis) = (router?.GetMethod( "OnGameControllerButton", Any ), router?.GetMethod( "OnGameControllerAxis", Any ));
		if ( connect is null || disconnect is null || onPadButton is null || onPadAxis is null || Pads( out var set ) is not { } pads )
			throw new OpError( $"this s&box version ({Sandbox.Application.Version}) takes a gamepad another way than Autopilot knows", 501 );
		padOn = on;
		if ( !on )
		{
			disconnect.Invoke( null, new object[] { PadId } );
			UsePad( false );
			return;
		}
		var others = pads.Cast<object>().ToArray();
		var (add, clear) = (set.GetType().GetMethod( "Add" ), set.GetType().GetMethod( "Clear" ));
		clear.Invoke( set, null );
		connect.Invoke( null, new object[] { PadId } );
		foreach ( var other in others ) add.Invoke( set, new[] { other } );
	}

	static void UsePad( bool on ) => typeof( Input ).GetProperty( "UsingController", Any )?.GetSetMethod( true )?.Invoke( null, new object[] { on } );

	static void SetPad( string key, double value )
	{
		Plug( true );
		if ( padButtons.TryGetValue( key, out var button ) )
			onPadButton.Invoke( null, new[] { PadId, Enum.Parse( onPadButton.GetParameters()[1].ParameterType, button.Code ), value != 0 } );
		else if ( padAxes.TryGetValue( key, out var axis ) )
			onPadAxis.Invoke( null, new[] { PadId, Enum.Parse( onPadAxis.GetParameters()[1].ParameterType, axis.Axis ), (int)(Math.Clamp( value, -1, 1 ) * axis.Sign * 32767) } );
		else throw new OpError( $"Unknown key {key}" );
		UsePad( true );  // (the engine sees to that only for a stick pushed right or down)
	}

	/// <summary>The gamepad button an input action is bound to ("Jump" -> Gamepad_FaceButton_Bottom), or null.</summary>
	public static string PadKeyOf( string action )
	{
		var code = Input.GetActions().FirstOrDefault( a => string.Equals( a.Name, action, StringComparison.OrdinalIgnoreCase ) )?.GamepadCode.ToString();
		return code is "LeftTrigger" or "RightTrigger" ? "Gamepad_" + code : padButtons.FirstOrDefault( p => p.Value.Binding == code ).Key;
	}

	/// <summary>The key an input action is bound to ("Jump" -> SpaceBar), or null.</summary>
	public static string KeyOf( string action )
	{
		var code = Input.GetActions().FirstOrDefault( a => string.Equals( a.Name, action, StringComparison.OrdinalIgnoreCase ) )?.KeyboardCode;
		if ( string.IsNullOrEmpty( code ) ) return null;
		return bound.TryGetValue( code, out var key ) ? key : code.Length == 1 ? code.ToUpperInvariant() : null;
	}

	static void Set( string key, bool down, double value = 1 )
	{
		if ( IsPad( key ) ) { SetPad( key, down ? value : 0 ); return; }
		Bind();
		var type = onKey.GetParameters()[0].ParameterType;
		var name = codes.TryGetValue( key, out var c ) ? c : "KEY_" + key.ToUpperInvariant();
		if ( !Enum.TryParse( type, name, out var code ) ) throw new OpError( $"Unknown key {key}" );
		if ( key.EndsWith( "MouseButton" ) ) onMouseButton.Invoke( null, new[] { code, down, 1 } );
		else onKey.Invoke( null, new[] { code, code, down, false } );
	}

	public static void Key( string key, string mode, double value, double seconds, double lease )
	{
		if ( mode == "release_all" ) { ReleaseAll(); return; }
		if ( key is "MouseX" or "MouseY" )
		{
			Bind();
			if ( mode == "press" ) mouse += key == "MouseX" ? new Vector2( (float)value, 0 ) : new Vector2( 0, (float)value );
			return;
		}
		if ( mode == "release" ) { Release( key ); return; }
		if ( !held.TryGetValue( key, out var h ) )
		{
			Set( key, true, value );
			Detectors.AgentPressed( key );
			held[key] = h = new Held();
		}
		else if ( h.Value != value && padAxes.ContainsKey( key ) ) Set( key, true, value );
		h.Value = value;
		h.Renewed = 0;
		h.Lease = lease > 0 ? (float)Math.Clamp( lease, 0.2, 10 ) : 2;
		h.Until = mode == "press" ? Ops.GameTime + TapSeconds : seconds > 0 ? Ops.GameTime + seconds : 0;
	}

	/// <summary>move: walks a way of the world's for some seconds, by the game's own movement keys (8 ways) or, where it has
	/// none or when asked (via "stick"), the gamepad's left stick (any way). Asked again each frame until it answers.</summary>
	public static Func<JsonNode> Move( JsonObject args, out float seconds )
	{
		if ( args["direction"] is not JsonObject ) throw new OpError( "move needs a direction {X, Y, Z}" );
		var body = Body.Need();
		var way = Kit.ToGame( args["direction"] ).WithZ( 0 ).Normal * MathF.Sign( (float)Ops.Num( args, "scale", 1 ) );
		var much = Math.Clamp( Math.Abs( Ops.Num( args, "scale", 1 ) ), 0, 1 );
		var keys = new[] { "Forward", "Backward", "Left", "Right" }.Select( KeyOf ).ToArray();
		var via = Ops.Str( args, "via", "auto" ) switch
		{
			"auto" => keys.All( k => k is not null ) ? "keys" : "stick", "stick" => "stick", "keys" when keys.All( k => k is not null ) => "keys",
			var other => throw new OpError( $"move can't go via {other} here ({(other == "keys" ? "the game has no keys for Forward, Backward, Left and Right" : "auto, keys or stick")})" ),
		};
		var (start, last) = (body.Middle, Math.Clamp( Ops.Num( args, "seconds", 0.35 ), 0, 30 ));
		var until = Ops.GameTime + last;
		seconds = (float)last * 4 + 10;
		string[] used = via == "stick" ? new[] { "Gamepad_LeftX", "Gamepad_LeftY" } : keys;
		return () =>
		{
			var there = body.Go.IsValid();
			if ( there && Ops.GameTime < until && !way.IsNearlyZero() )
			{
				var turn = body.Scene.Camera is { } cam && cam.IsValid() ? cam.WorldRotation : body.Go.WorldRotation;
				turn = Rotation.FromYaw( turn.Yaw() );
				var (ahead, right) = (way.Dot( turn.Forward ), way.Dot( turn.Right ));
				if ( via == "stick" ) { Key( used[0], "hold", right * much, 0, 0.5 ); Key( used[1], "hold", ahead * much, 0, 0.5 ); }
				else
					foreach ( var (key, on) in new[] { (keys[0], ahead > 0.38f), (keys[1], ahead < -0.38f), (keys[2], right < -0.38f), (keys[3], right > 0.38f) } )
						if ( on ) Key( key, "hold", 1, 0, 0.5 ); else Release( key );
				return null;
			}
			foreach ( var key in used ) Release( key );
			return new JsonObject { ["moved"] = there ? Kit.Length( (body.Middle - start).Length ) : 0, ["via"] = via };
		};
	}

	/// <summary>The mouse goes to a place on the game's screen (pixels from its top left), as the window says it did.</summary>
	public static void Point( Vector2 at )
	{
		(pointed, sincePointed) = (at, 0);
		Move( at );
	}

	static void Move( Vector2 at )
	{
		Bind();
		var by = at - Mouse.Position;
		onMousePosition.Invoke( null, new object[] { at.x, at.y, by.x, by.y } );
	}

	static void Release( string key )
	{
		if ( held.Remove( key ) ) Set( key, false );
	}

	public static void ReleaseAll()
	{
		foreach ( var key in held.Keys.ToArray() ) Release( key );
		mouse = default;
	}

	public static void Tick()
	{
		var scene = Game.IsPlaying ? Game.ActiveScene : null;
		KeepOut( scene is not null && Run.Welcomed && Run.Active );
		if ( scene is null || LostLink )
		{
			LostLink = false;
			if ( held.Count > 0 ) ReleaseAll();
		}
		if ( scene is null && padOn ) Plug( false );
		if ( scene is not null ) Body.Track();
		if ( padOn && held.Keys.Any( IsPad ) ) UsePad( true );  // (any stir of the mouse ends it)
		if ( scene != hooked )
		{
			hook?.Dispose();
			hook = null;
			hooked = null;
			if ( scene is null ) return;
			Bind();
			hook = (IDisposable)addHook.Invoke( scene, new object[] { GameObjectSystem.Stage.StartUpdate, -10000, (Action)Look, "Autopilot", "Look" } );
			hooked = scene;
		}
		if ( scene is null ) { pointed = null; return; }
		if ( pointed is { } at )
		{
			if ( held.Keys.Any( k => k.EndsWith( "MouseButton" ) ) ) sincePointed = 0;
			if ( sincePointed > 2 ) pointed = null;
			else if ( Mouse.Position.Distance( at ) > 1 ) Move( at );
		}
		foreach ( var (key, h) in held.ToArray() )
			if ( h.Until > 0 ? Ops.GameTime >= h.Until : h.Renewed > h.Lease ) Release( key );
	}

	/// <summary>The mouse counts asked for, turned to degrees as the engine turns its own (Input.ComputeAnalogLook).</summary>
	static void Look()
	{
		if ( mouse == default ) return;
		var half = MathF.Max( 1, MathF.Max( Screen.Width, Screen.Height ) * 0.5f );
		var scale = Preferences.Sensitivity * 10f / half;
		Input.MouseDelta += new Vector2( mouse.x, -mouse.y );
		Input.AnalogLook += new Angles( -mouse.y * scale, -mouse.x * scale, 0 );
		mouse = default;
	}
}
