// How things look and what is about the player: a thing's parts, lights, effects and highlight; what the player holds,
// touches, and has over its head.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

public static class Looks
{
	static JsonArray Names( IEnumerable<string> names ) => new( names.Select( n => (JsonNode)n ).ToArray() );

	static string ModelOf( ModelRenderer r ) => r.Model?.ResourceName is { Length: > 0 } name ? name : null;

	static IEnumerable<string> Parts( IEnumerable<ModelRenderer> all ) => all.OrderByDescending( r => r.Bounds.Size.Length ).Select( ModelOf ).Where( n => n is not null ).Distinct().Take( 8 );

	/// <summary>A thing's look, as the other plugins': only what there is.</summary>
	public static JsonObject Of( GameObject thing )
	{
		var o = new JsonObject();
		var all = thing.Components.GetAll( FindMode.EnabledInSelfAndDescendants ).Take( 400 ).ToArray();
		if ( Parts( all.OfType<ModelRenderer>() ).ToArray() is { Length: > 0 } parts ) o["parts"] = Names( parts );
		var lights = all.OfType<Light>().ToArray();
		if ( lights.Length > 0 ) o["lights"] = new JsonObject { ["on"] = lights.Length, ["brightness"] = Math.Round( lights.Max( l => MathF.Max( l.LightColor.r, MathF.Max( l.LightColor.g, l.LightColor.b ) ) ), 2 ) };
		if ( all.OfType<ParticleEffect>().Where( e => e.ParticleCount > 0 ).Select( e => World.NameOf( e.GameObject ) ).Distinct().Take( 6 ).ToArray() is { Length: > 0 } effects ) o["effects"] = Names( effects );
		if ( all.Any( c => c is HighlightOutline ) ) o["highlighted"] = true;
		if ( all.OfType<ModelPhysics>().Any( m => m.MotionEnabled ) ) o["limp"] = true;
		return o;
	}

	/// <summary>What hangs from the player or its camera and isn't its own body, and every object of it.</summary>
	public static (JsonArray Held, HashSet<GameObject> Parts) Held( Body player, CameraComponent cam )
	{
		var (list, parts) = (new JsonArray(), new HashSet<GameObject>());
		var sources = cam.GameObject.Components.GetAll<ModelRenderer>( FindMode.EnabledInSelfAndDescendants );
		if ( player is not null ) sources = sources.Concat( player.Go.Components.GetAll<ModelRenderer>( FindMode.EnabledInSelfAndDescendants ) );
		// (where a thing can hang: the player, the camera, a body's bones, the body)
		bool Stop( GameObject g ) => g == player?.Go || g == cam.GameObject || g.Flags.Contains( GameObjectFlags.Bone ) || g.Components.Get<SkinnedModelRenderer>() is not null;
		var groups = new Dictionary<GameObject, List<ModelRenderer>>();
		foreach ( var r in sources.Distinct() )
		{
			if ( Stop( r.GameObject ) || r is SkinnedModelRenderer { BoneMergeTarget: not null } ) continue;  // (its body, and the clothes on it)
			var root = r.GameObject;
			while ( root.Parent is { } up and not Scene && !Stop( up ) ) root = up;
			if ( root.Parent is null or Scene || root.Parent == player?.Go && r.Bounds.Contains( player.Middle ) ) continue;
			(groups.TryGetValue( root, out var g ) ? g : groups[root] = new()).Add( r );
		}
		foreach ( var (root, drawn) in groups.OrderBy( g => World.PathOf( g.Key ) ) )
		{
			foreach ( var r in drawn ) parts.Add( r.GameObject );
			if ( list.Count >= 6 ) continue;
			var box = BBox.FromBoxes( drawn.Select( r => r.Bounds ) );
			var item = new JsonObject
			{
				["name"] = World.NameOf( root ), ["path"] = World.PathOf( root ), ["look"] = new JsonObject { ["parts"] = Names( Parts( drawn ) ) },
				["center"] = Kit.Point( box.Center ), ["size"] = Kit.Size( box.Size ), ["distance"] = Kit.Length( box.ClosestPoint( cam.WorldPosition ).Distance( cam.WorldPosition ) ),
			};
			if ( root.Parent != player?.Go ) item["attached_at"] = root.Parent.Name;
			list.Add( item );
		}
		return (list, parts);
	}

	/// <summary>The things the player's sides touch (not the ground under it).</summary>
	public static JsonArray Touching( Body p )
	{
		var reach = new Vector3( p.Radius + 2, p.Radius + 2, MathF.Max( 1, p.Height * 0.5f - p.Step ) );
		var box = new BBox( p.Middle + Vector3.Up * p.Step * 0.5f - reach, p.Middle + Vector3.Up * p.Step * 0.5f + reach );
		var ground = p.Ground;
		return Names( p.Scene.FindInPhysics( box ).Where( g => g.IsValid() && !p.Owns( g ) && g != ground ).Select( World.ThingOf ).Distinct().Select( World.NameOf ).Take( 6 ) );
	}

	/// <summary>What is over the player's head, and how far above it.</summary>
	public static JsonObject Overhead( Body p, float reach )
	{
		var head = p.Feet + Vector3.Up * p.Height;
		var hit = p.Trace().Ray( head - Vector3.Up, head + Vector3.Up * reach ).WithCollisionRules( p.Go.Tags ).Run();
		return hit.Hit && hit.GameObject.IsValid() ? new JsonObject { ["thing"] = World.NameOf( World.ThingOf( hit.GameObject ) ), ["clearance"] = Kit.Length( MathF.Max( 0, hit.Distance - 1 ) ) } : null;
	}
}
