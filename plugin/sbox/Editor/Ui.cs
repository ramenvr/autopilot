// The game's UI: the texts on screen, the controls (s&box's own, and any panel that listens for clicks), and using them.
// What a panel listens for isn't public API: an engine update may move it (Clickable then knows the built-in controls).

using Editor;
using Sandbox;
using Sandbox.UI;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;
using Button = Sandbox.UI.Button;
using Checkbox = Sandbox.UI.Checkbox;
using Label = Sandbox.UI.Label;

namespace AutopilotSbox;

public static class Ui
{
	const BindingFlags Any = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

	public record Control( string Id, string Kind, string Owner, Panel Panel, bool World );

	/// <summary>Every panel shown, with the component it is drawn by, once each.</summary>
	static IEnumerable<(PanelComponent Owner, Panel Panel)> Panels()
	{
		var seen = new HashSet<Panel>();
		// (the innermost first: a component's panel can sit inside another component's)
		foreach ( var c in World.Scene().GetAllComponents<PanelComponent>().Where( c => c.Panel is { IsVisible: true } ).OrderByDescending( c => Depth( c.Panel ) ).ToArray() )
			foreach ( var p in c.Panel.Descendants.Prepend( c.Panel ) )
				if ( p.IsVisible && seen.Add( p ) ) yield return (c, p);
	}

	static int Depth( Panel p )
	{
		var n = 0;
		for ( ; p.Parent is not null; p = p.Parent ) n++;
		return n;
	}

	/// <summary>Whether it is drawn on a thing in the world (a sign, a screen), not on the player's screen.</summary>
	static bool InWorld( PanelComponent c ) => c.Components.GetInAncestorsOrSelf<Sandbox.WorldPanel>() is not null;

	public static string TextOf( Panel p ) => p is Label l ? l.Text : string.Join( " ", p.Descendants.OfType<Label>().Where( x => x.IsVisible && !string.IsNullOrWhiteSpace( x.Text ) ).Select( x => x.Text.Trim() ) );

	static string Cut( string s, int n = 60 ) => s.Length <= n ? s : s[..n] + "…";

	static string Unique( ISet<string> taken, string key )
	{
		var k = key;
		for ( var n = 2; !taken.Add( k ); n++ ) k = $"{key}#{n}";
		return k;
	}

	/// <summary>The texts on screen, by `<Component>.<element id>`.</summary>
	public static JsonObject Texts()
	{
		var (o, taken) = (new JsonObject(), new HashSet<string>());
		foreach ( var (owner, panel) in Panels() )
			if ( panel is Label { Text: { Length: > 0 } text } && !InWorld( owner ) ) o[Unique( taken, $"{owner.GetType().Name}.{panel.Id ?? "Label"}" )] = text;
		return o;
	}

	/// <summary>The words on a thing: its text components' and its world panels'.</summary>
	public static List<string> WordsOn( GameObject thing )
	{
		var words = thing.Components.GetAll<TextRenderer>( FindMode.EnabledInSelfAndDescendants ).Select( t => t.Text )
			.Concat( thing.Components.GetAll<PanelComponent>( FindMode.EnabledInSelfAndDescendants ).Where( c => c.Panel is { IsVisible: true } && InWorld( c ) ).SelectMany( c => c.Panel.Descendants.OfType<Label>().Where( l => l.IsVisible ).Select( l => l.Text ) ) );
		return words.Where( w => !string.IsNullOrWhiteSpace( w ) ).Select( w => Cut( w.Trim() ) ).Take( 4 ).ToList();
	}

	// -- the controls ----------------------------------------------------------------------------------------

	static readonly FieldInfo listeners = typeof( Panel ).GetField( "_eventListeners", Any );
	static readonly Dictionary<(Type, string[]), bool> overrides = new();

	/// <summary>Whether a click on it does something: it listens for one (`onclick=` in Razor), or its class handles them.</summary>
	static bool Clickable( Panel p ) => Handles( p, clicks, "OnClick", "OnMouseDown" );
	static readonly string[] clicks = { "onclick", "onmousedown", "onmouseup" }, drags = { "ondragstart", "ondrag" }, drops = { "ondrop", "ondragenter" };

	static bool Handles( Panel p, string[] events, params string[] methods )
	{
		if ( !overrides.TryGetValue( (p.GetType(), events), out var own ) )
			own = overrides[(p.GetType(), events)] = methods.Any( n => p.GetType().GetMethods( Any ).Any( m => m.Name == n && m.GetParameters().Length == 1 && !m.DeclaringType.Assembly.GetName().Name.StartsWith( "Sandbox." ) ) );
		if ( own ) return true;
		if ( listeners?.GetValue( p ) is not { } set || set.GetType().GetProperty( "List", Any )?.GetValue( set ) is not IEnumerable all ) return false;
		foreach ( var each in all )
			if ( each.GetType().GetField( "EventName", Any )?.GetValue( each ) is string name && events.Contains( name.ToLowerInvariant() ) ) return true;
		return false;
	}

	static string KindOf( Panel p ) => p switch
	{
		DropDown => "dropdown", Button => "button", Checkbox or SwitchControl => "toggle", SliderControl => "slider", TextEntry => "text", _ => Clickable( p ) ? "button" : Handles( p, drags, "OnDragStart", "OnDrag" ) ? "draggable" : Handles( p, drops, "OnDrop", "OnDragEnter" ) ? "drop_target" : null,
	};

	public static List<Control> Controls()
	{
		var (found, taken) = (new List<Control>(), new HashSet<string>());
		foreach ( var (owner, panel) in Panels() )
		{
			if ( KindOf( panel ) is not { } kind || Ancestors( panel ).Any( a => a is DropDown or Checkbox or SwitchControl or SliderControl or TextEntry ) ) continue;  // (a control's own parts)
			var words = kind is "text" or "slider" ? "" : Cut( TextOf( panel ), 40 );
			var name = panel.Id ?? (words != "" ? words : panel.Classes?.Split( ' ', StringSplitOptions.RemoveEmptyEntries ).FirstOrDefault() ?? panel.ElementName ?? kind);
			found.Add( new Control( Unique( taken, $"{owner.GetType().Name}.{name}" ), kind, owner.GetType().Name, panel, InWorld( owner ) ) );
		}
		return found;
	}

	static IEnumerable<Panel> Ancestors( Panel p )
	{
		for ( p = p.Parent; p is not null; p = p.Parent ) yield return p;
	}

	static bool Enabled( Panel p ) => !Ancestors( p ).Prepend( p ).Any( x => x.HasClass( "disabled" ) || x is Button { Disabled: true } or TextEntry { Disabled: true } );

	/// <summary>ui: the controls on screen ({"id", "kind", "name", "owner", "label", "enabled", ...}), as the other plugins'.</summary>
	public static JsonObject List() => new() { ["elements"] = new JsonArray( Controls().Select( c =>
	{
		var (p, label) = (c.Panel, Cut( TextOf( c.Panel ) ));
		var o = new JsonObject { ["id"] = c.Id, ["kind"] = c.Kind, ["name"] = p.Id ?? "", ["owner"] = c.Owner, ["label"] = label, ["enabled"] = Enabled( p ) };
		// (an arrow or a bare box says little: the words beside it do)
		if ( label.Length <= 2 && p.Parent is { } row && Cut( TextOf( row ) ) is { Length: > 0 } near && near != label ) o["near"] = near;
		if ( !string.IsNullOrEmpty( p.Classes ) ) o["class"] = p.Classes;
		if ( c.World ) o["world"] = true;
		else
		{
			var at = p.Box.Rect.Center;
			(o["screen_x"], o["screen_y"]) = (Math.Round( at.x / Screen.Width * 2 - 1, 3 ), Math.Round( 1 - at.y / Screen.Height * 2, 3 ));
		}
		switch ( p )
		{
			case DropDown d: o["selected"] = d.Selected?.Title ?? d.Value?.ToString() ?? ""; o["options"] = new JsonArray( d.Options.Take( 20 ).Select( x => (JsonNode)x.Title ).ToArray() ); break;
			case Checkbox t: o["checked"] = t.Checked; break;
			case SwitchControl t: o["checked"] = t.Value; break;
			case SliderControl s: (o["value"], o["min"], o["max"]) = (Math.Round( s.Value, 4 ), s.Min, s.Max); break;
			case TextEntry t: (o["text"], o["placeholder"]) = (t.Text ?? "", t.Placeholder ?? ""); break;
		}
		return (JsonNode)o;
	} ).ToArray() ) };

	// -- using them ------------------------------------------------------------------------------------------

	static void Mouse( Panel p, string what, string button = "mouseleft" ) => p.CreateEvent( new MousePanelEvent( what, p, button ) );

	static void Click( Panel p )
	{
		Mouse( p, "onmousedown" );
		Mouse( p, "onmouseup" );
		Mouse( p, "onclick" );
	}

	/// <summary>ui_act {"id", "action": "drag", "to": another's id}: by the mouse, as a player: pressed over the one, moved
	/// to the other in steps, let go there. Asked again each frame until it answers.</summary>
	public static Func<JsonNode> Drag( JsonObject args )
	{
		Control The( string id ) => Controls().FirstOrDefault( c => c.Id == id ) ?? throw new OpError( $"No UI element {id} on screen", 404 );
		var (from, to) = (The( Ops.Str( args, "id" ) ), The( Ops.Str( args, "to" ) ));
		if ( from.World || to.World ) throw new OpError( "only what is on the player's screen can be dragged", 409 );
		if ( !Enabled( from.Panel ) ) throw new OpError( $"{from.Id} is disabled", 409 );
		if ( !MouseFree ) throw new OpError( "the game holds the mouse (its cursor is hidden): nothing can be dragged now", 409 );
		Detectors.AgentPressed( from.Id );
		var (a, step) = (from.Panel.Box.Rect.Center, 0);
		const int moves = 12;
		return () =>
		{
			step++;
			if ( step > 2 ) Hands.Key( "LeftMouseButton", "hold", 1, 0, 1 );  // (the mouse is there a frame before it is pressed)
			if ( step < moves + 6 )
			{
				var b = to.Panel.IsValid() ? to.Panel.Box.Rect.Center : a;
				Hands.Point( Vector2.Lerp( a, b, Math.Clamp( (step - 3) / (float)moves, 0, 1 ) ) );
				return null;
			}
			Hands.Key( "LeftMouseButton", "release", 1, 0, 0 );
			return new JsonObject { ["via"] = "mouse" };
		};
	}

	static bool MouseFree => Sandbox.Mouse.Visibility != MouseVisibility.Hidden;

	/// <summary>ui_act: {"id", "action": "click"|"right_click"|"double_click"|"set", "value"?, "text"?, "option"?}; "drag" is Drag's.</summary>
	public static JsonNode Act( JsonObject args )
	{
		var (id, action) = (Ops.Str( args, "id" ), Ops.Str( args, "action", "click" ));
		var p = Controls().FirstOrDefault( c => c.Id == id )?.Panel ?? throw new OpError( $"No UI element {id} on screen", 404 );
		if ( !Enabled( p ) ) throw new OpError( $"{id} is disabled", 409 );
		Detectors.AgentPressed( id );
		switch ( action )
		{
			case "right_click": Mouse( p, "onrightclick", "mouseright" ); return null;
			case "double_click": Click( p ); Mouse( p, "ondoubleclick" ); return null;
			case "click" when p is not (SliderControl or TextEntry or DropDown): Click( p ); return null;
			case "click" or "set": break;
			default: throw new OpError( $"ui_act has no action {action} here (click, right_click, double_click, set, drag)", 400 );
		}
		switch ( p )
		{
			case Checkbox t: if ( t.Checked != Ops.Bool( args, "value", !t.Checked ) ) Mouse( p, "onclick" ); break;
			case SwitchControl t: if ( t.Value != Ops.Bool( args, "value", !t.Value ) ) Mouse( p, "onmousedown" ); break;
			case SliderControl s:
				var v = Math.Clamp( (float)Ops.Num( args, "value", s.Value ), MathF.Min( s.Min, s.Max ), MathF.Max( s.Min, s.Max ) );
				// (as a drag sets it, telling the game; else the plain value)
				if ( typeof( SliderControl ).GetMethod( "SetFromInput", Any, new[] { typeof( float ) } ) is { } set ) set.Invoke( s, new object[] { v } );
				else { s.Value = v; s.OnValueChanged?.Invoke( v ); }
				break;
			case DropDown d:
				var wanted = Ops.Str( args, "option", Ops.Str( args, "text" ) );
				if ( wanted == "" && action == "click" ) { Click( p ); break; }
				d.Selected = d.Options.FirstOrDefault( o => string.Equals( o.Title, wanted, StringComparison.OrdinalIgnoreCase ) || string.Equals( o.Value?.ToString(), wanted, StringComparison.OrdinalIgnoreCase ) )
					?? throw new OpError( $"{id} has no option {wanted}: {string.Join( ", ", d.Options.Take( 20 ).Select( o => o.Title ) )}", 404 );
				break;
			case TextEntry t:
				if ( action == "click" && !args.ContainsKey( "text" ) ) { t.Focus(); break; }
				t.Text = Ops.Str( args, "text" );
				t.OnValueChanged();
				t.CreateEvent( "onsubmit", t.Text );
				break;
			default: throw new OpError( $"{id} takes no value", 400 );
		}
		return null;
	}
}
