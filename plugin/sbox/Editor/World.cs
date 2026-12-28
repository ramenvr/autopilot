// The game's objects: their paths, the kit frame, values as JSON, and reads and writes of their members.

using Editor;
using Sandbox;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;

namespace AutopilotSbox;

/// <summary>s&amp;box: x forward, y left, z up, inches; yaw turns left, pitch down. The kit: X forward, Y right, Z up,
/// centimetres; yaw turns right, pitch up.</summary>
public static class Kit
{
	public const float Cm = 2.54f;
	static double R( double v, int digits = 1 ) => double.IsFinite( v ) ? Math.Round( v, digits ) : 0;
	public static JsonObject Point( Vector3 v ) => new() { ["X"] = R( v.x * Cm ), ["Y"] = R( -v.y * Cm ), ["Z"] = R( v.z * Cm ) };
	public static JsonObject Size( Vector3 v ) => new() { ["X"] = R( v.x * Cm ), ["Y"] = R( v.y * Cm ), ["Z"] = R( v.z * Cm ) };
	public static JsonObject Direction( Vector3 v ) => new() { ["X"] = R( v.x, 3 ), ["Y"] = R( -v.y, 3 ), ["Z"] = R( v.z, 3 ) };
	public static double Length( float inches ) => R( inches * Cm );
	public static double Yaw( Rotation r ) => R( -r.Yaw(), 2 );
	public static double Pitch( Rotation r ) => R( -r.Pitch(), 2 );
	public static JsonObject Rotation( Rotation r ) => new() { ["Pitch"] = Pitch( r ), ["Yaw"] = Yaw( r ), ["Roll"] = R( r.Roll(), 2 ) };
	public static Vector3 ToGame( JsonNode v ) => new( (float)(double)v["X"] / Cm, -(float)(double)v["Y"] / Cm, (float)(double)v["Z"] / Cm );
}

public static class World
{
	public const BindingFlags Members = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
	static readonly Dictionary<Guid, string> pathOf = new();
	static readonly Dictionary<string, Guid> idOf = new();
	static readonly WeakReference<Scene> named = new( null );  // (the scene the paths are of: not kept in memory once it closed)

	/// <summary>Another scene plays (or the same one again): the paths are its own.</summary>
	static void NamesOf( Scene scene )
	{
		if ( named.TryGetTarget( out var of ) && of == scene ) return;
		pathOf.Clear();
		idOf.Clear();
		named.SetTarget( scene );
	}

	/// <summary>/Level/Door; of several with one name under one parent, the second is Door@1. An object keeps its path
	/// while it lives, and a path is never given to another.</summary>
	public static string PathOf( GameObject go )
	{
		if ( go is null || go is Scene ) return "";
		NamesOf( go.Scene );
		if ( pathOf.TryGetValue( go.Id, out var path ) ) return path;
		var stem = PathOf( go.Parent ) + "/" + go.Name.Replace( '/', '_' ).Replace( '|', '_' ).Replace( '@', '_' );
		path = stem;
		for ( var n = 1; idOf.ContainsKey( path ); n++ ) path = $"{stem}@{n}";
		pathOf[go.Id] = path;
		idOf[path] = go.Id;
		return path;
	}

	public static string NameOf( GameObject go ) => PathOf( go ).Split( '/' )[^1];

	public static IEnumerable<GameObject> All() => Scene().GetAllObjects( true ).Where( g => g is not Sandbox.Scene );

	public static Scene Scene() => Game.IsPlaying && Game.ActiveScene.IsValid() ? Game.ActiveScene : throw new OpError( "The game isn't playing", 409 );

	/// <summary>A GameObject ("/Door") or a component ("/Door|Door"); null when it is gone.</summary>
	public static object Resolve( string path )
	{
		var parts = path.Split( '|' );
		NamesOf( Scene() );
		if ( !idOf.ContainsKey( parts[0] ) ) foreach ( var go in All() ) PathOf( go );
		if ( !idOf.TryGetValue( parts[0], out var id ) ) return null;
		var found = Scene().Directory.FindByGuid( id );
		if ( !found.IsValid() ) return null;
		if ( parts.Length == 1 ) return found;
		return found.Components.GetAll().FirstOrDefault( c => c.GetType().Name == parts[1] || c.GetType().FullName == parts[1] );
	}

	/// <summary>An object with nothing of its own (a folder of the scene), or a manager the game builds its level under:
	/// no body of its own, and more drawn under it than one thing has.</summary>
	static bool IsGroup( GameObject go )
	{
		if ( groups.TryGetValue( go.Id, out var known ) ) return known;
		var own = go.Components.GetAll( FindMode.EverythingInSelf ).ToArray();
		var body = own.Any( c => c is Renderer or Collider or Rigidbody or PlayerController or CharacterController );
		return groups[go.Id] = own.Length == 0 || !body && go.Components.GetAll<ModelRenderer>( FindMode.EnabledInSelfAndDescendants ).Skip( ManagerParts ).Any();
	}

	const int ManagerParts = 64;
	static readonly Dictionary<Guid, bool> groups = new();
	static RealTimeSince sinceGroups;

	/// <summary>The thing a part belongs to: the topmost object over it that isn't a group.</summary>
	public static GameObject ThingOf( GameObject go )
	{
		if ( sinceGroups > 1 ) { groups.Clear(); sinceGroups = 0; }
		var thing = go;
		for ( var g = go; g.IsValid() && g is not Sandbox.Scene; g = g.Parent ) if ( !IsGroup( g ) ) thing = g;
		return thing;
	}

	public static bool HasType( GameObject go, string type ) => go.Components.GetAll().Any( c =>
	{
		for ( var t = c.GetType(); t is not null && t != typeof( object ); t = t.BaseType ) if ( t.Name == type || t.FullName == type ) return true;
		return c.GetType().GetInterfaces().Any( i => i.Name == type );
	} );

	// -- values ----------------------------------------------------------------------------------------------

	public static JsonNode ToJson( object v, int depth = 0 )
	{
		switch ( v )
		{
			case null: return null;
			case string s: return s;
			case bool b: return b;
			case float f: return float.IsFinite( f ) ? f : null;
			case double d: return double.IsFinite( d ) ? d : null;
			case Enum e: return e.ToString();
			case Vector3 p: return new JsonObject { ["x"] = p.x, ["y"] = p.y, ["z"] = p.z };
			case Vector2 p: return new JsonObject { ["x"] = p.x, ["y"] = p.y };
			case Angles a: return new JsonObject { ["pitch"] = a.pitch, ["yaw"] = a.yaw, ["roll"] = a.roll };
			case Rotation r: return ToJson( r.Angles() );
			case GameObject go: return go.IsValid() ? PathOf( go ) : "";
			case Component c: return c.IsValid() ? $"{PathOf( c.GameObject )}|{c.GetType().Name}" : "";
			case Resource res: return res.ResourcePath;
		}
		if ( v.GetType().IsPrimitive ) return JsonValue.Create( Convert.ToDouble( v ) );
		if ( v is IEnumerable list && depth < 2 )
		{
			var a = new JsonArray();
			foreach ( var item in list ) { if ( a.Count >= 50 ) break; a.Add( ToJson( item, depth + 1 ) ); }
			return a;
		}
		return v.ToString();
	}

	static object FromJson( JsonNode v, Type type )
	{
		if ( v is null ) return null;
		if ( type == typeof( Vector3 ) ) return new Vector3( (float)(double)v["x"], (float)(double)v["y"], (float)(double)v["z"] );
		if ( type == typeof( Angles ) || type == typeof( Rotation ) )
		{
			var a = new Angles( (float)(double)v["pitch"], (float)(double)v["yaw"], (float)(double)(v["roll"] ?? 0.0) );
			return type == typeof( Angles ) ? a : a.ToRotation();
		}
		if ( type.IsEnum ) return Enum.Parse( type, (string)v, true );
		if ( type == typeof( GameObject ) ) return Resolve( (string)v ) as GameObject;
		if ( typeof( Component ).IsAssignableFrom( type ) ) return Resolve( (string)v );
		return System.Text.Json.JsonSerializer.Deserialize( v, type );
	}

	// -- members ---------------------------------------------------------------------------------------------

	public static bool IsGameType( Type t ) => t.Assembly != typeof( Component ).Assembly;

	/// <summary>The object itself, then (for a GameObject) its components, the game's own first.</summary>
	static IEnumerable<object> Holders( object o )
	{
		yield return o;
		if ( o is GameObject go )
			foreach ( var c in go.Components.GetAll( FindMode.EverythingInSelf ).OrderByDescending( c => IsGameType( c.GetType() ) ) ) yield return c;
	}

	public static MemberInfo Member( Type type, string name )
	{
		for ( var t = type; t is not null; t = t.BaseType )
		{
			var p = t.GetProperty( name, Members | BindingFlags.DeclaredOnly );
			if ( p is not null && p.GetIndexParameters().Length == 0 ) return p;
			var f = t.GetField( name, Members | BindingFlags.DeclaredOnly );
			if ( f is not null ) return f;
		}
		return null;
	}

	/// <summary>The box round its colliders (its drawn box when nothing of it collides, or when asked).</summary>
	public static BBox BoxOf( GameObject go, bool visual )
	{
		var colliders = visual ? Array.Empty<Collider>() : go.Components.GetAll<Collider>( FindMode.EnabledInSelfAndDescendants ).ToArray();
		return colliders.Length > 0 ? BBox.FromBoxes( colliders.Select( c => c.GetWorldBounds() ) ) : go.GetBounds();
	}

	static object Need( string path ) => Resolve( path ) ?? throw new OpError( $"Object {path} does not exist", 404 );

	public static JsonNode Property( JsonObject body )
	{
		var path = (string)body["objectPath"];
		var o = Need( path );
		var name = (string)body["propertyName"];
		if ( string.IsNullOrEmpty( name ) ) return Props( o );
		foreach ( var holder in Holders( o ) )
		{
			var m = Member( holder.GetType(), name );
			if ( m is null ) continue;
			if ( body["propertyValue"] is JsonObject set )
			{
				Detectors.AgentMoved();
				if ( m is PropertyInfo w ) w.SetValue( holder, FromJson( set[name], w.PropertyType ) );
				else ((FieldInfo)m).SetValue( holder, FromJson( set[name], ((FieldInfo)m).FieldType ) );
				return new JsonObject();
			}
			return new JsonObject { [name] = ToJson( m is PropertyInfo p ? p.GetValue( holder ) : ((FieldInfo)m).GetValue( holder ) ) };
		}
		throw new OpError( $"{path} has no property {name}", 404 );
	}

	static JsonObject Props( object o )
	{
		var all = new JsonObject();
		if ( o is GameObject go )
		{
			all["Name"] = go.Name;
			all["WorldPosition"] = ToJson( go.WorldPosition );
			all["Tags"] = ToJson( go.Tags.TryGetAll().ToArray() );
			all["components"] = new JsonArray( go.Components.GetAll( FindMode.EverythingInSelf ).Select( c => ToJson( c ) ).ToArray() );
			return all;
		}
		for ( var t = o.GetType(); t is not null && t != typeof( Component ) && t != typeof( object ); t = t.BaseType )
		{
			foreach ( var f in t.GetFields( Members | BindingFlags.DeclaredOnly ) )
				if ( !f.Name.StartsWith( '<' ) && !all.ContainsKey( f.Name ) ) all[f.Name] = ToJson( f.GetValue( o ) );
			foreach ( var p in t.GetProperties( Members | BindingFlags.DeclaredOnly ) )
			{
				if ( !p.CanRead || p.GetIndexParameters().Length > 0 || all.ContainsKey( p.Name ) ) continue;
				try { all[p.Name] = ToJson( p.GetValue( o ) ); } catch ( Exception ) { }  // (a getter that throws now)
			}
		}
		return all;
	}

	public static JsonNode Call( JsonObject body )
	{
		var path = (string)body["objectPath"];
		var name = (string)body["functionName"];
		var given = body["parameters"] as JsonObject ?? new JsonObject();
		ParameterInfo[] near = null;
		foreach ( var holder in Holders( Need( path ) ) )
		{
			for ( var t = holder.GetType(); t is not null; t = t.BaseType )
			{
				foreach ( var m in t.GetMethods( Members | BindingFlags.DeclaredOnly ).Where( m => m.Name == name && !m.ContainsGenericParameters ) )
				{
					var ps = m.GetParameters();
					near ??= ps;
					if ( given.Any( g => ps.All( p => p.Name != g.Key ) ) || ps.Any( p => !p.HasDefaultValue && !given.ContainsKey( p.Name ) ) ) continue;
					var args = ps.Select( p => given.ContainsKey( p.Name ) ? FromJson( given[p.Name], p.ParameterType ) : p.DefaultValue ).ToArray();
					Detectors.AgentMoved();
					return new JsonObject { ["ReturnValue"] = ToJson( m.Invoke( holder, args ) ) };
				}
			}
		}
		if ( near is null ) throw new OpError( $"{path} has no method {name}", 404 );
		var takes = near.Length == 0 ? "no arguments" : string.Join( ", ", near.Select( p => $"{p.Name}: {p.ParameterType.Name}" ) );
		var unknown = given.Select( g => g.Key ).Where( k => near.All( p => p.Name != k ) ).ToArray();
		throw new OpError( unknown.Length > 0 ? $"{name}: unknown argument(s) {string.Join( ", ", unknown )}; it takes {takes}" : $"{name} needs more arguments; it takes {takes}" );
	}

	public static JsonNode Describe( JsonObject body )
	{
		var o = Need( (string)body["objectPath"] );
		var types = new List<Type>();
		foreach ( var h in Holders( o ) ) types.Add( h.GetType() );
		return new JsonObject
		{
			["Name"] = o is GameObject go ? NameOf( go ) : o.GetType().Name,
			["Class"] = o.GetType().Name,
			["Properties"] = new JsonArray( types.SelectMany( t => t.GetProperties( Members | BindingFlags.DeclaredOnly ) ).Select( p => (JsonNode)$"{p.Name}: {p.PropertyType.Name}" ).Take( 200 ).ToArray() ),
			["Functions"] = new JsonArray( types.Where( IsGameType ).SelectMany( t => t.GetMethods( Members | BindingFlags.DeclaredOnly ) ).Where( m => !m.IsSpecialName )
				.Select( m => (JsonNode)$"{m.Name}({string.Join( ", ", m.GetParameters().Select( p => p.Name ) )})" ).Take( 200 ).ToArray() ),
		};
	}
}
