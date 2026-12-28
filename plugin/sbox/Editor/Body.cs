// The player: the object context {"player": path} chose; else s&box's PlayerController; else an object with a CharacterController; else one tagged
// "player"; else one whose name starts with "Player".

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;

namespace AutopilotSbox;

public sealed class Body
{
	public GameObject Go;
	PlayerController pc;
	CharacterController cc;

	/// <summary>The path chosen as the player, kept over restarts; null: found.</summary>
	public static string Chosen { get; private set; }

	/// <summary>context {"player": path}: what the player is, in a game whose own isn't found ("" goes back to finding it).</summary>
	public static void Choose( string path )
	{
		if ( path != "" && World.Resolve( path.Split( '|' )[0] ) is not GameObject ) throw new OpError( $"No object {path}", 404 );
		Chosen = path == "" ? null : path.Split( '|' )[0];
		moved = default;
	}

	public static void Forget() => Chosen = null;

	static Body Of( GameObject go ) => new() { Go = go, pc = go.Components.Get<PlayerController>(), cc = go.Components.Get<CharacterController>() };

	public static Body Find()
	{
		if ( !Game.IsPlaying || !Game.ActiveScene.IsValid() ) return null;
		var scene = Game.ActiveScene;
		if ( Chosen is not null && World.Resolve( Chosen ) is GameObject chosen ) return Of( chosen );
		var p = Mine( scene.GetAllComponents<PlayerController>() );
		if ( p is not null ) return new Body { Go = p.GameObject, pc = p };
		var controllers = scene.GetAllComponents<CharacterController>().ToArray();
		var c = Mine( controllers.Where( x => Tagged( x.GameObject ) ) ) ?? Mine( controllers.Where( x => x.Components.Get<NavMeshAgent>() is null ) );
		if ( c is not null ) return new Body { Go = c.GameObject, cc = c };
		var all = scene.GetAllObjects( true ).Where( g => g is not Sandbox.Scene ).ToArray();
		// (the topmost of the tagged: tags go down to the children)
		var go = all.Where( g => Tagged( g ) && !(g.Parent is { } up and not Sandbox.Scene && Tagged( up )) ).OrderBy( g => g.IsProxy ).FirstOrDefault()
			?? all.Where( g => g.Name.StartsWith( "Player", StringComparison.OrdinalIgnoreCase ) && g.Components.GetAll<Renderer>( FindMode.EnabledInSelfAndDescendants ).Any() ).OrderBy( g => g.IsProxy ).FirstOrDefault();
		return go is null ? null : new Body { Go = go };
	}

	static bool Tagged( GameObject g ) => g.Tags.Has( "player" );
	static T Mine<T>( IEnumerable<T> all ) where T : Component => all.OrderBy( c => c.IsProxy ).FirstOrDefault();

	public static Body Need() => Find() ?? throw new OpError( "No player (no PlayerController or CharacterController in the scene, and nothing tagged \"player\" or named Player). If something else is the player, name it: request(\"context\", {\"player\": path})" );

	public Scene Scene => Go.Scene;
	public Vector3 Feet => pc is not null || cc is not null ? Go.WorldPosition : Go.WorldPosition.WithZ( Box.Mins.z );
	public Vector3 Middle => Feet + Vector3.Up * Height * 0.5f;
	BBox Box => World.BoxOf( Go, false );
	public float Height => pc?.BodyHeight ?? cc?.Height ?? MathF.Max( 1, Box.Size.z );
	public float Radius => pc?.BodyRadius * 0.5f ??  // (the engine makes the body BodyRadius wide)
		 cc?.Radius ?? MathF.Max( 1, MathF.Min( Box.Size.x, Box.Size.y ) * 0.5f );
	Sandbox.Movement.MoveModeWalk Walk => pc?.Components.Get<Sandbox.Movement.MoveModeWalk>();
	public float Step => Walk?.StepUpHeight ?? cc?.StepHeight ?? 18;
	public float Slope => Walk?.GroundAngle ?? cc?.GroundAngle ?? 45;
	public Vector3 Velocity => pc?.Velocity ?? cc?.Velocity ?? Go.Components.Get<Rigidbody>()?.Velocity ?? (moved.Id == Go.Id ? moved.Speed : default);
	/// <summary>Whether something moves it by physics (a script moves the others: no falling to speak of).</summary>
	public bool Physical => pc is not null || cc is not null || Go.Components.Get<Rigidbody>() is not null;

	// How fast a body moves that nothing says the speed of (a script moves it): by where it was
	static (Guid Id, Vector3 At, double Time, Vector3 Speed) moved;

	public static void Track()
	{
		if ( Find() is not { Physical: false } b ) return;
		var (at, now) = (b.Go.WorldPosition, Ops.GameTime);
		if ( moved.Id != b.Go.Id || now < moved.Time || now - moved.Time > 1 ) moved = (b.Go.Id, at, now, default);
		else if ( now - moved.Time >= 0.05 ) moved = (b.Go.Id, at, now, (at - moved.At) / (float)(now - moved.Time));
	}

	public Component Controller => pc ?? (Component)cc;

	public float? WalkSpeed => pc?.WalkSpeed ?? Named( "WalkSpeed", "MoveSpeed", "MovementSpeed", "RunSpeed", "Speed" );
	public float? JumpSpeed => pc?.JumpSpeed ?? Named( "JumpSpeed", "JumpForce", "JumpPower", "JumpStrength" );

	/// <summary>A number of the game's own components on the player that goes by one of these names.</summary>
	float? Named( params string[] names )
	{
		foreach ( var name in names )
			foreach ( var c in Go.Components.GetAll( FindMode.EnabledInSelfAndDescendants ).Where( c => World.IsGameType( c.GetType() ) ) )
			{
				var v = World.Member( c.GetType(), name ) switch { PropertyInfo p when p.CanRead => p.GetValue( c ), FieldInfo f => f.GetValue( c ), _ => null };
				if ( v is float or double or int ) return Convert.ToSingle( v );
			}
		return null;
	}

	SceneTraceResult Under() => Trace().Ray( Feet + Vector3.Up * 4, Feet + Vector3.Down * 4 ).WithCollisionRules( Go.Tags ).Run();
	public bool OnGround => pc?.IsOnGround ?? cc?.IsOnGround ?? Under().Hit;
	public GameObject Ground => pc is not null ? pc.GroundObject : cc is not null ? cc.GroundObject : Under().GameObject;

	public SceneTrace Trace() => Scene.Trace.IgnoreGameObjectHierarchy( Go );
	public bool Owns( GameObject g ) => g.IsAncestor( Go );  // (whether Go is g or over it)
}
