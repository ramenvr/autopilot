// The view's openings (doorways and gaps round the player) and ways up (ramps and stairs), with their lanes: the Unity
// plugin's ViewSpace.cs, with its names and constants, probed with s&box's traces.
// Everything here is in metres on the kit's axes: x forward, y right, z up (K and U convert).

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

/// <summary>What stops the player's body: rays, its capsule swept, the floor under a place.</summary>
public sealed class Probe
{
	const float Metre = 0.0254f;
	readonly Body body;
	public readonly float Radius, HalfHeight, StepHeight, WalkableZ, Feet;
	public readonly Vector3 Me;  // (the body's middle)
	/// <summary>Where the feet were when the last sweep stopped.</summary>
	public Vector3 Stopped;

	public struct Hit { public Vector3 Normal, Point; public float Distance; public GameObject Thing; }

	public Probe( Body player )
	{
		body = player;
		(Radius, HalfHeight) = (player.Radius * Metre, player.Height * Metre * 0.5f);
		StepHeight = MathF.Max( 0.05f, player.Step * Metre );
		WalkableZ = MathF.Cos( player.Slope.DegreeToRadian() );
		Me = K( player.Middle );
		Feet = K( player.Feet ).z;
	}

	public static Vector3 K( Vector3 v ) => new Vector3( v.x, -v.y, v.z ) * Metre;
	static Vector3 U( Vector3 v ) => new Vector3( v.x, -v.y, v.z ) / Metre;
	public static JsonObject Told( Vector3 k ) => Kit.Point( U( k ) );
	static Vector3 Turned( Vector3 v ) => new( v.x, -v.y, v.z );

	static bool Read( SceneTraceResult r, out Hit hit )
	{
		hit = default;
		if ( !r.Hit ) return false;
		hit = new Hit { Normal = Turned( r.Normal ), Point = K( r.HitPosition ), Distance = r.Distance * Metre, Thing = r.GameObject.IsValid() ? World.ThingOf( r.GameObject ) : null };
		return true;
	}

	/// <summary>The first thing along a line that stops the body.</summary>
	public bool Line( Vector3 a, Vector3 b, out Hit hit ) => Read( body.Trace().Ray( U( a ), U( b ) ).WithCollisionRules( body.Go.Tags ).Run(), out hit );

	/// <summary>The first thing along a line that stops a look.</summary>
	public bool Sight( Vector3 a, Vector3 b, out Hit hit ) => Read( body.Trace().Ray( U( a ), U( b ) ).Run(), out hit );

	/// <summary>Whether a place can be seen, but for the last `slack` of the way.</summary>
	public bool Sees( Vector3 eye, Vector3 at, float slack ) => !Sight( eye, at, out var block ) || block.Distance >= (at - eye).Length - slack;

	/// <summary>Its own capsule, a hair thinner and a step's height off the floor, from one place for the feet to another:
	/// whether something stops it.</summary>
	public bool Sweep( Vector3 fromFeet, Vector3 toFeet, out Hit hit )
	{
		var r = MathF.Max( 0.01f, Radius - 0.02f );
		float low = StepHeight + 0.02f + r, high = MathF.Max( low, HalfHeight * 2 - 0.02f - r );
		var capsule = new Capsule( Vector3.Up * (low / Metre), Vector3.Up * (high / Metre), r / Metre );
		var got = body.Trace().Capsule( capsule, U( fromFeet ), U( toFeet ) ).WithCollisionRules( body.Go.Tags ).Run();
		Stopped = got.StartedSolid ? fromFeet : Vector3.Lerp( fromFeet, toFeet, got.Fraction );
		return Read( got, out hit ) || got.StartedSolid;
	}

	/// <summary>What is right ahead at the knees and the chest, within one and a half body widths, and how far past the
	/// body's side; null where nothing is.</summary>
	public JsonObject PointBlank( float yaw )
	{
		var knee = MathF.Max( StepHeight + 0.05f, HalfHeight * 0.56f );
		var chest = MathF.Max( knee + 0.1f, HalfHeight * 1.24f );
		var way = new Vector3( MathF.Cos( yaw.DegreeToRadian() ), MathF.Sin( yaw.DegreeToRadian() ), 0 );
		var near = Radius * 4;
		var o = new JsonObject { ["knee"] = null, ["chest"] = null, ["within"] = Math.Round( (near - Radius) * 100 ) };
		var nearest = float.MaxValue;
		foreach ( var (key, above) in new[] { ("knee", knee), ("chest", chest) } )
		{
			var from = Me.WithZ( Feet + above );
			if ( !Line( from, from + way * near, out var hit ) || hit.Normal.z >= WalkableZ ) continue;
			o[key] = Math.Round( MathF.Max( 0, hit.Distance - Radius ) * 100 );
			if ( hit.Distance >= nearest ) continue;
			nearest = hit.Distance;
			if ( hit.Thing is not null ) o["thing"] = World.NameOf( hit.Thing );
			var flat = hit.Normal.WithZ( 0 ).Normal;
			o["normal"] = new JsonObject { ["X"] = Math.Round( flat.x, 2 ), ["Y"] = Math.Round( flat.y, 2 ) };
		}
		return o;
	}

	/// <summary>The floor straight under a place, no further than depth: how high, and whether a body stands on it.</summary>
	public bool Floor( Vector3 from, float depth, out float z, out bool walkable )
	{
		(z, walkable) = (0, false);
		if ( !Line( from, from - Vector3.Up * depth, out var hit ) ) return false;
		(z, walkable) = (hit.Point.z, hit.Normal.z >= WalkableZ);
		return true;
	}
}

public sealed class Space
{
	// (the other plugins' constants, in metres)
	const float RayDegrees = 1, Deeper = 1.5f, DeeperShare = 0.3f, Sector = 15, SameHeight = 0.6f, Flatness = 0.08f, SeenShare = 1.2f, Aside = 0.12f;
	const int MaxOpenings = 5, OpeningsTried = 8, EdgeSteps = 3;
	const float WayEvery = 5, Pace = 0.4f, WayReach = 15, WayRise = 1, FootApart = 1.5f;
	const int MaxWaysUp = 3, SideProbes = 2, LaneHalvings = 3;
	const float LaneStep = 0.2f, LaneReach = 6, LaneDeep = 30, LaneBelow = 10;

	class RayAt { public float Yaw, Knee, Chest; public GameObject Thing; public float Open => MathF.Min( Knee, Chest ); }

	class Gap
	{
		public Vector3 Middle, Along, Out;
		public float Width, Beyond, Distance;
		public GameObject Near, Far;
	}

	class WayUp
	{
		public Vector3 Foot, Top;
		public float FootDistance, TopDistance;
		public double Degrees;
		public bool Side, Reach = true, Lane;
		public float Width, Clear;
		public (Stop By, float Depth) Right, Left;
		public Stop Below;
		public float Rise => Top.z - Foot.z;
	}

	/// <summary>What ends a lane to one side.</summary>
	enum Stop { Open, Wall, Drop, Unseen }

	readonly Probe p;
	readonly Vector3 eye;
	readonly float yaw, fov, left, reach, knee, chest;
	readonly RayAt[] rays;

	static Vector3 Dir( float degrees ) => new( MathF.Cos( degrees.DegreeToRadian() ), MathF.Sin( degrees.DegreeToRadian() ), 0 );
	static float YawOf( Vector3 from, Vector3 to ) => MathF.Atan2( to.y - from.y, to.x - from.x ).RadianToDegree();
	static float Across( Vector3 a, Vector3 b ) => (a - b).WithZ( 0 ).Length;
	static double Cm( float metres ) => Math.Round( metres * 100 );
	double Turn( float degrees ) => Math.Round( MathX.NormalizeDegrees( degrees - yaw + 180 ) - 180 );
	Vector3 PointOf( float degrees, float distance ) => Me2 + Dir( degrees ) * distance;
	Vector3 Me2 => p.Me.WithZ( 0 );

	/// <param name="view">the camera; its horizontal field of view is looked through</param>
	public Space( Body player, CameraComponent view, float reachInches )
	{
		p = new Probe( player );
		eye = Probe.K( view.WorldPosition );
		yaw = -view.WorldRotation.Yaw();
		var aspect = Screen.Height > 0 ? Screen.Width / Screen.Height : 16f / 9;
		var half = MathF.Tan( view.FieldOfView.DegreeToRadian() * 0.5f );
		fov = view.FovAxis == CameraComponent.Axis.Vertical ? 2 * MathF.Atan( half * aspect ).RadianToDegree() : view.FieldOfView;
		left = yaw - fov * 0.5f;
		reach = reachInches * 0.0254f;
		var height = p.HalfHeight * 2;
		knee = MathF.Max( p.StepHeight + 0.05f, height * 0.28f );
		chest = MathF.Max( knee + 0.1f, height * 0.62f );
		rays = new RayAt[Math.Clamp( (int)(fov / RayDegrees) + 1, 3, 361 )];
		for ( var i = 0; i < rays.Length; i++ )
		{
			var ray = rays[i] = new RayAt { Yaw = MathF.Min( left + i * RayDegrees, yaw + fov * 0.5f ) };
			ray.Knee = Depth( ray.Yaw, knee, out var low );
			ray.Chest = Depth( ray.Yaw, chest, out var high );
			ray.Thing = high ?? low;
		}
	}

	float Depth( float degrees, float above, out GameObject thing )
	{
		var from = p.Me.WithZ( p.Feet + above );
		var hit = p.Line( from, from + Dir( degrees ) * reach, out var h );
		thing = hit ? h.Thing : null;
		return hit ? h.Distance : reach;
	}

	static float DeeperThan( float near ) => MathF.Max( Deeper, DeeperShare * near );
	bool Standing( int i ) => i >= 0 && i < rays.Length && rays[i].Knee < reach && rays[i].Chest < reach && MathF.Abs( rays[i].Knee - rays[i].Chest ) <= SameHeight;

	// -- openings --------------------------------------------------------------------------------------------

	/// <summary>The way a wall runs beside an opening's edge, or zero when it isn't flat there.</summary>
	Vector3 WallWay( int side, int step )
	{
		int a = side + step, b = side + 2 * step;
		if ( !Standing( a ) || !Standing( b ) ) return default;
		var from = PointOf( rays[side].Yaw, rays[side].Open );
		var run = PointOf( rays[b].Yaw, rays[b].Open ) - from;
		if ( run.Length < 0.1f ) return default;
		var u = run.Normal;
		var w = PointOf( rays[a].Yaw, rays[a].Open ) - from;
		return MathF.Abs( u.x * w.y - u.y * w.x ) > Flatness ? default : u;
	}

	/// <summary>An opening's edge, between the last ray that meets the wall and the first that goes past it.</summary>
	Vector3 Edge( RayAt near, RayAt far )
	{
		var (nearYaw, farYaw, depth) = (near.Yaw, far.Yaw, near.Open);
		for ( var s = 0; s < EdgeSteps; s++ )
		{
			var mid = (nearYaw + farYaw) * 0.5f;
			var open = MathF.Min( Depth( mid, knee, out _ ), Depth( mid, chest, out _ ) );
			if ( open <= depth + DeeperThan( depth ) * 0.5f ) (nearYaw, depth) = (mid, open);
			else farYaw = mid;
		}
		return PointOf( nearYaw, depth );
	}

	Vector3 Outward( Vector3 along, Vector3 middle )
	{
		var side = new Vector3( -along.y, along.x, 0 );
		return Vector3.Dot( side, middle - Me2 ) < 0 ? -side : side;
	}

	Gap GapOf( int i, int k )
	{
		Vector3 l = PointOf( rays[i].Yaw, rays[i].Open ), r = PointOf( rays[k].Yaw, rays[k].Open );
		var chord = (r - l).Length;
		if ( chord < SeenShare * p.Radius ) return null;
		var outward = Outward( (r - l).Normal, (l + r) * 0.5f );
		var beyond = float.MaxValue;
		for ( var j = i + 1; j < k; j++ ) beyond = MathF.Min( beyond, Vector3.Dot( PointOf( rays[j].Yaw, rays[j].Open ) - l, outward ) );
		if ( beyond < p.Radius ) return null;
		Vector3 near = Edge( rays[i], rays[i + 1] ), far = Edge( rays[k], rays[k - 1] );
		var along = WallWay( i, -1 );
		if ( along != default ) far = near + along * Vector3.Dot( far - near, along );
		else if ( (along = WallWay( k, 1 )) != default ) near = far + along * Vector3.Dot( near - far, along );
		var width = (far - near).Length;
		if ( width < SeenShare * p.Radius ) return null;
		var middle = (near + far) * 0.5f;
		return new Gap
		{
			Width = width, Along = (far - near) / width, Middle = middle, Out = Outward( (far - near) / width, middle ), Beyond = beyond,
			Near = rays[i].Thing, Far = rays[k].Thing, Distance = Across( middle, p.Me ),
		};
	}

	public JsonArray Openings()
	{
		var gaps = new List<Gap>();
		for ( var i = 0; i + 1 < rays.Length; i++ )
		{
			if ( !Standing( i ) || rays[i + 1].Open - rays[i].Open < DeeperThan( rays[i].Open ) ) continue;
			for ( var k = i + 2; k < rays.Length; k++ )
			{
				if ( !Standing( k ) || rays[k - 1].Open - rays[k].Open < DeeperThan( rays[k].Open ) ) continue;
				if ( GapOf( i, k ) is { } gap ) { gaps.Add( gap ); i = k - 1; }
				break;
			}
		}
		var told = new JsonArray();
		foreach ( var gap in gaps.OrderBy( g => g.Distance ).Take( OpeningsTried ) )
			if ( told.Count < MaxOpenings && Tell( gap ) is { } o ) told.Add( o );
		return told;
	}

	JsonObject Tell( Gap gap )
	{
		float before = p.Radius + 0.4f, after = p.Radius + 0.6f, down = chest + 6;
		float zBefore = p.Feet, zIn = p.Feet, zAfter = p.Feet;
		bool wBefore = false, wIn = false, wAfter = false;
		var middle = gap.Middle;
		var floor = p.Floor( (middle - gap.Out * before).WithZ( p.Feet + chest ), down, out zBefore, out wBefore )
			&& p.Floor( middle.WithZ( p.Feet + chest ), down, out zIn, out wIn ) && p.Floor( (middle + gap.Out * after).WithZ( p.Feet + chest ), down, out zAfter, out wAfter );
		if ( !floor ) zBefore = zIn = zAfter = p.Feet;
		if ( !p.Sees( eye, middle.WithZ( zIn + chest ), 0.3f ) ) return null;  // (hidden from the eyes)
		var step = MathF.Max( MathF.Abs( zIn - zBefore ), MathF.Abs( zAfter - zIn ) );
		var passes = false;
		if ( floor && wBefore && wIn && wAfter && step <= p.StepHeight + 0.01f )
			foreach ( var aside in new[] { 0, Aside, -Aside, 2 * Aside, -2 * Aside } )
			{
				var line = gap.Middle + gap.Along * aside;
				if ( p.Sweep( (line - gap.Out * before).WithZ( zBefore ), (line + gap.Out * after).WithZ( zAfter ), out _ ) ) continue;
				(passes, middle) = (true, line);
				break;
			}
		var beyond = (middle + gap.Out * after).WithZ( zAfter );
		var stopped = p.Sweep( p.Me.WithZ( p.Feet ), beyond, out var hit );
		var o = new JsonObject
		{
			["at"] = Probe.Told( middle.WithZ( zIn ) ), ["turn"] = Turn( YawOf( p.Me, middle ) ), ["distance"] = Cm( Across( middle, p.Me ) ), ["width"] = Cm( gap.Width ),
			["yaw"] = Math.Round( YawOf( default, gap.Out ) ), ["depth_beyond"] = Cm( MathF.Min( gap.Beyond, reach ) ),
		};
		if ( floor ) (o["floor_step"], o["floor_above_feet"]) = (Cm( step ), Cm( zIn - p.Feet ));
		o["reachable_straight"] = !stopped;
		if ( stopped )
		{
			o["blocked_at"] = Cm( Across( p.Stopped, p.Me ) );
			if ( hit.Thing is not null ) o["blocked_by"] = World.NameOf( hit.Thing );
		}
		o["passable"] = passes;
		var head = beyond + Vector3.Up * p.HalfHeight * 2;
		if ( p.Sight( head, head + Vector3.Up * 20, out var roof ) && roof.Thing is not null ) o["into"] = World.NameOf( roof.Thing );
		if ( (gap.Near ?? gap.Far) is { } wall ) o["wall"] = World.NameOf( wall );
		if ( gap.Near is not null && gap.Far is not null ) o["sides"] = new JsonArray( World.NameOf( gap.Near ), World.NameOf( gap.Far ) );
		return o;
	}

	/// <summary>How far it is clear at the knees and the chest, by 15 degree sectors of the view.</summary>
	public JsonArray Free()
	{
		var free = new JsonArray();
		for ( var from = 0f; from < fov - 0.5f; from += Sector )
		{
			var within = rays.Where( r => r.Yaw - left >= from - 0.01f && r.Yaw - left < from + Sector - 0.01f ).ToArray();
			free.Add( new JsonObject
			{
				["turn"] = Math.Round( (from + MathF.Min( from + Sector, fov )) * 0.5 - fov * 0.5 ),
				["knee"] = Math.Round( within.Select( r => r.Knee ).DefaultIfEmpty( reach ).Min() * 10 ) * 10, ["chest"] = Math.Round( within.Select( r => r.Chest ).DefaultIfEmpty( reach ).Min() * 10 ) * 10,
			} );
		}
		return free;
	}

	// -- ways up ---------------------------------------------------------------------------------------------

	bool FloorAt( Vector3 at, float near, out float z ) => p.Floor( at.WithZ( near + p.StepHeight + 0.05f ), p.StepHeight * 2 + 0.65f, out z, out var walkable ) && walkable;

	/// <summary>From a tread up (sign 1) or down (-1) the way, as far as it goes on that way.</summary>
	Vector3 March( Vector3 from, Vector3 way, float sign )
	{
		Vector3 last = from, end = from;
		var level = 0;
		for ( var gone = Pace; gone <= WayReach && level < 2; gone += Pace )
		{
			var next = from + way * gone;
			if ( p.Line( last + Vector3.Up * knee, next.WithZ( last.z + knee ), out _ ) || !FloorAt( next, last.z, out var z ) || MathF.Abs( z - last.z ) > p.StepHeight + 0.01f ) break;
			next = next.WithZ( z );
			if ( (z - last.z) * sign > 0.03f ) (level, end) = (0, next);
			else if ( ++level == 1 && sign < 0 ) end = next;
			last = next;
		}
		return end;
	}

	/// <summary>A way up seen from its side: a tread above the feet along this look, with one higher and one lower by it.</summary>
	WayUp FromTheSide( float degrees, float sightTo, List<WayUp> found )
	{
		var to = MathF.Min( WayReach, MathF.Min( reach, sightTo - p.Radius ) );
		var probes = 0;
		for ( var o = Pace; o <= to && probes < SideProbes; o += Pace )
		{
			if ( !p.Floor( PointOf( degrees, o ).WithZ( eye.z ), eye.z - p.Feet + p.StepHeight + 0.05f, out var z, out var walkable ) || !walkable || z < p.Feet + p.StepHeight + 0.05f ) continue;
			var tread = PointOf( degrees, o ).WithZ( z );
			if ( found.Any( k => z <= k.Top.z + 0.05f && FromSegment( tread, k.Foot, k.Top ) <= FootApart ) ) return null;
			if ( !p.Sees( eye, tread + Vector3.Up * 0.05f, 0.2f ) ) continue;
			probes++;
			float best = 0, bestYaw = 0;
			void Try( float toward )
			{
				var w = Dir( toward ) * Pace;
				if ( !FloorAt( tread + w, z, out var up ) || !FloorAt( tread - w, z, out var down ) ) return;
				float rise = up - z, drop = z - down;
				if ( rise > 0.03f && rise <= p.StepHeight + 0.01f && drop > 0.03f && drop <= p.StepHeight + 0.01f && MathF.Min( rise, drop ) > best ) (best, bestYaw) = (MathF.Min( rise, drop ), toward);
			}
			for ( var d = 0; d < 8; d++ ) Try( d * 45 );
			if ( best <= 0 ) continue;
			var coarse = bestYaw;
			Try( coarse - 22.5f );
			Try( coarse + 22.5f );
			Vector3 foot = March( tread, -Dir( bestYaw ), -1 ), top = March( tread, Dir( bestYaw ), 1 );
			if ( MathF.Abs( foot.z - p.Feet ) > p.StepHeight + 0.05f || top.z - foot.z < WayRise ) continue;
			return new WayUp
			{
				Foot = foot, Top = top, FootDistance = Across( foot, p.Me ), TopDistance = Across( top, p.Me ), Degrees = YawOf( p.Me, foot ), Side = true,
				Reach = !p.Sweep( p.Me.WithZ( p.Feet ), foot, out _ ),
			};
		}
		return null;
	}

	static float FromSegment( Vector3 at, Vector3 a, Vector3 b )
	{
		var ab = (b - a).WithZ( 0 );
		var t = ab.LengthSquared < 1e-6f ? 0 : Math.Clamp( Vector3.Dot( (at - a).WithZ( 0 ), ab ) / ab.LengthSquared, 0, 1 );
		return Across( at, a + ab * t );
	}

	/// <summary>A way up walked straight along this look, from the player's feet.</summary>
	WayUp Ahead( float degrees, float flat )
	{
		var last = p.Me.WithZ( p.Feet );
		Vector3 foot = default, top = default;
		float footDistance = -1, topDistance = 0, rise = 0;
		var level = 0;
		for ( var o = Pace; o <= MathF.Min( WayReach, reach ); o += Pace )
		{
			var next = PointOf( degrees, o );
			var z = last.z;
			var clear = MathF.Abs( z - p.Feet ) <= 0.05f && o <= flat - p.Radius;
			if ( !clear && (p.Line( last + Vector3.Up * knee, next.WithZ( z + knee ), out _ ) || p.Line( last + Vector3.Up * chest, next.WithZ( z + chest ), out _ )) ) break;
			if ( !FloorAt( next, z, out var floor ) || MathF.Abs( floor - z ) > p.StepHeight + 0.01f ) break;
			if ( floor > z + 0.03f )
			{
				if ( footDistance < 0 ) (footDistance, foot) = (o - Pace, last);
				level = 0;
			}
			else if ( footDistance >= 0 && ++level >= 2 && z - foot.z >= WayRise ) break;
			else if ( footDistance >= 0 && level >= 3 && z - foot.z < WayRise ) (footDistance, level, rise) = (-1, 0, 0);
			last = next.WithZ( floor );
			if ( footDistance >= 0 && floor - foot.z > rise ) (rise, topDistance, top) = (floor - foot.z, o, last);
		}
		if ( footDistance < 0 || rise < WayRise ) return null;
		return new WayUp { Foot = foot, Top = top, FootDistance = footDistance, TopDistance = topDistance, Degrees = degrees };
	}

	public JsonArray WaysUp()
	{
		var found = new List<WayUp>();
		for ( var off = 0f; off <= fov + 0.01f; off += WayEvery )
		{
			var nearest = rays[Math.Clamp( (int)MathF.Round( off / RayDegrees ), 0, rays.Length - 1 )];
			var way = Ahead( left + off, nearest.Open );
			if ( way is null ) way = FromTheSide( left + off, nearest.Chest, found );
			else if ( !p.Sees( eye, way.Foot + Vector3.Up * 0.3f, 0.3f ) ) way = null;
			if ( way is not null ) found.Add( way );
		}
		var kept = new List<WayUp>();
		foreach ( var way in found.OrderBy( w => w.FootDistance ) )
		{
			var same = kept.FindIndex( k => Across( k.Foot, way.Foot ) <= FootApart );
			if ( same >= 0 ) { if ( way.Rise > kept[same].Rise ) kept[same] = way; }
			else if ( kept.Count < MaxWaysUp ) kept.Add( way );
		}
		foreach ( var way in kept ) Lane( way );
		return new JsonArray( kept.Select( w => (JsonNode)Tell( w ) ).ToArray() );
	}

	JsonObject Tell( WayUp way )
	{
		var o = new JsonObject
		{
			["turn"] = Turn( (float)way.Degrees ), ["distance_to_foot"] = Cm( way.FootDistance ), ["rises_by"] = Cm( way.Rise ), ["top_distance"] = Cm( way.TopDistance ),
			["foot"] = Probe.Told( way.Foot ), ["top"] = Probe.Told( way.Top ),
		};
		if ( way.Side ) (o["seen_from"], o["reachable_straight"]) = ("side", way.Reach);
		static JsonObject Side( (Stop By, float Depth) s )
		{
			var told = new JsonObject { ["by"] = s.By.ToString().ToLowerInvariant() };
			if ( s.By == Stop.Drop ) told["depth"] = Cm( s.Depth );
			return told;
		}
		if ( way.Lane )
			o["lane"] = new JsonObject
			{
				["width"] = Cm( way.Width ), ["right"] = Side( way.Right ), ["left"] = Side( way.Left ),
				["below"] = new JsonObject { ["clear"] = Cm( way.Clear ), ["by"] = way.Below == Stop.Open ? "reach" : way.Below.ToString().ToLowerInvariant() },
			};
		var head = way.Foot + Vector3.Up * p.HalfHeight * 2;
		if ( p.Sight( head, head + Vector3.Up * 20, out var over ) && over.Thing is not null ) o["inside"] = World.NameOf( over.Thing );
		return o;
	}

	/// <summary>How far a body can step aside from a place, and what ends it.</summary>
	float Spread( Vector3 at, Vector3 dir, float most, bool seen, out Stop by, out float drop )
	{
		float z = at.z, good = 0;
		bool Try( float o, out float floor, out Stop why, out float fall )
		{
			(floor, why, fall) = (z, Stop.Wall, 0);
			Vector3 from = at + dir * good, to = at + dir * o;
			if ( p.Line( from.WithZ( z + knee ), to.WithZ( z + knee ), out _ ) ) return false;
			if ( p.Floor( to.WithZ( z + p.StepHeight + 0.05f ), p.StepHeight * 2 + 0.1f, out var f, out var walk ) && f >= z - p.StepHeight - 0.01f )
			{
				if ( f > z + p.StepHeight + 0.01f || !walk ) return false;
				if ( seen && !p.Sees( eye, to.WithZ( f + 0.05f ), 0.2f ) ) { why = Stop.Unseen; return false; }
				floor = f;
				return true;
			}
			why = seen && !p.Sees( eye, to.WithZ( z + 0.05f ), 0.2f ) ? Stop.Unseen : Stop.Drop;
			fall = p.Floor( to.WithZ( z ), LaneDeep, out var low, out _ ) ? z - low : LaneDeep;
			return false;
		}
		(by, drop) = (Stop.Open, 0);
		for ( var o = LaneStep; o <= most + 0.001f; o += LaneStep )
		{
			if ( Try( o, out var floor, out by, out drop ) ) { (good, z, by) = (o, floor, Stop.Open); continue; }
			var far = o;
			for ( var h = 0; h < LaneHalvings; h++ )
			{
				var mid = (good + far) * 0.5f;
				if ( Try( mid, out var midZ, out _, out _ ) ) (good, z) = (mid, midZ);
				else far = mid;
			}
			return good;
		}
		return most;
	}

	/// <summary>A way up's lane: its middle line (foot and top moved onto it), its width, and what is to each side.</summary>
	void Lane( WayUp way )
	{
		var rough = (way.Top - way.Foot).WithZ( 0 ).Normal;
		if ( rough == default ) return;
		var side = new Vector3( -rough.y, rough.x, 0 );  // (the kit's right of the way up)
		var middles = new Vector3[2];
		var chords = new float[2];
		var ends = new (Stop By, float Depth)[2, 2];
		for ( var k = 0; k < 2; k++ )
		{
			var at = Vector3.Lerp( way.Foot, way.Top, (k + 1) / 3f );
			if ( !FloorAt( at, at.z, out var z ) ) return;
			at = at.WithZ( z );
			var right = Spread( at, side, LaneReach, false, out ends[k, 0].By, out ends[k, 0].Depth );
			var back = Spread( at, -side, LaneReach, false, out ends[k, 1].By, out ends[k, 1].Depth );
			middles[k] = at + side * ((right - back) * 0.5f);
			chords[k] = right + back;
		}
		var up = (middles[1] - middles[0]).WithZ( 0 );
		up = up.Length < p.Radius ? rough : up.Normal;
		Vector3 foot = March( middles[0], -up, -1 ), top = March( middles[1], up, 1 );
		if ( MathF.Abs( foot.z - way.Foot.z ) > p.StepHeight + 0.05f || top.z - foot.z < WayRise ) return;
		(way.Foot, way.Top, way.Lane) = (foot, top, true);
		(way.FootDistance, way.TopDistance, way.Degrees) = (Across( foot, p.Me ), Across( top, p.Me ), YawOf( p.Me, foot ));
		way.Width = MathF.Min( chords[0], chords[1] ) * MathF.Abs( side.x * up.y - side.y * up.x );
		(Stop By, float Depth) Worst( int j )
		{
			var (a, b) = (ends[0, j], ends[1, j]);
			if ( a.By == Stop.Drop && b.By == Stop.Drop ) return a.Depth >= b.Depth ? a : b;
			return a.By == Stop.Drop ? a : b.By == Stop.Drop ? b : a.By == Stop.Wall ? a : b;
		}
		(way.Right, way.Left) = (Worst( 0 ), Worst( 1 ));
		way.Clear = Spread( foot, -up, LaneBelow, true, out way.Below, out _ );
	}
}
