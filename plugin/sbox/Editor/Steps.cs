// The panel's Steps page: a run's decisions in a list, the last in view while it plays, and one of them in full.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;

namespace AutopilotSbox;

public sealed class StepsView : Widget
{
	public static StepsView Shown;  // (the panel's, for the live test)
	readonly ComboBox which;
	readonly LineEdit find;
	readonly ListView list;
	readonly Label detail, none;
	readonly Button before, after, live;
	readonly ScrollArea about;
	List<Decision> rows = new();
	Decision picked;
	bool changes;
	int drawn = -1;
	RealTimeSince sinceDrawn = 10;

	public StepsView( Widget parent ) : base( parent )
	{
		Shown = this;
		Layout = Layout.Column();
		Layout.Spacing = 6;
		var row = Layout.AddRow();
		row.Spacing = 6;
		which = row.Add( new ComboBox( this ) { ToolTip = "Which decisions to list" } );
		which.AddItem( "All", onSelected: () => Only( false ), selected: true );
		which.AddItem( "Changes", onSelected: () => Only( true ) );
		find = row.Add( new LineEdit( this ) { PlaceholderText = "Find an action" }, 1 );
		find.TextEdited += _ => Again();
		none = Layout.Add( new Label( "" ) { WordWrap = true, Color = Theme.TextLight } );
		list = Layout.Add( new ListView( this ) { ItemSize = new Vector2( 0, 24 ), ItemSpacing = 0, Margin = 0, ItemPaint = PaintRow }, 3 );
		list.ItemClicked = o => Pick( o as Decision );
		row = Layout.AddRow();
		row.Spacing = 6;
		before = row.Add( new Button( "", "chevron_left" ) { ToolTip = "The step before", Clicked = () => Go( -1 ) } );
		after = row.Add( new Button( "", "chevron_right" ) { ToolTip = "The step after", Clicked = () => Go( 1 ) } );
		live = row.Add( new Button( "Follow the last", "vertical_align_bottom" ) { Clicked = () => Pick( null ) }, 1 );
		about = Layout.Add( new ScrollArea( this ), 4 );
		about.Canvas = new Widget( about ) { Layout = Layout.Column() };
		about.Canvas.Layout.Margin = new Sandbox.UI.Margin( 6, 4, 14, 4 );
		detail = about.Canvas.Layout.Add( new Label( "" ) { WordWrap = true, TextSelectable = true } );
		about.Canvas.Layout.AddStretchCell();
	}

	public int Rows => rows.Count;
	public string Detail => detail.Text;

	public void Only( bool changed )
	{
		changes = changed;
		Again();
	}

	public void Find( string words )
	{
		find.Text = words;
		Again();
	}

	void Again() => (drawn, sinceDrawn) = (-1, 10);

	public void Pick( Decision d )
	{
		picked = d;
		Again();
	}

	public void Go( int by )
	{
		if ( rows.Count == 0 ) return;
		var at = picked is null ? rows.Count - 1 : rows.IndexOf( picked );
		Pick( rows[Math.Clamp( at + by, 0, rows.Count - 1 )] );
		list.ScrollTo( picked );
	}

	[EditorEvent.Frame]
	public void Frame()
	{
		if ( !Visible || drawn == Decisions.Version || sinceDrawn < 0.25f ) return;
		(drawn, sinceDrawn) = (Decisions.Version, 0);
		if ( picked is not null && !Decisions.All.Contains( picked ) ) picked = null;
		var words = (find.Text ?? "").Trim();
		rows = Decisions.All.Where( d => (!changes || d.Changed) && (words == "" || d.Chosen.Contains( words, StringComparison.OrdinalIgnoreCase )) ).ToList();
		list.SetItems( rows );
		var shown = picked ?? rows.LastOrDefault();
		none.Text = rows.Count > 0 ? "" : Decisions.All.Count > 0 ? "No step like that" : Run.Active ? "No steps yet: they come once the game is played" : "Each decision of a run is listed here. Start one, or show one from History.";
		none.Visible = rows.Count == 0;
		list.Visible = about.Visible = rows.Count > 0;
		foreach ( var b in new[] { before, after, live } ) b.Visible = rows.Count > 0;
		live.Enabled = picked is not null;
		live.Text = Run.Active ? "Follow live" : "Show the last";
		detail.Text = shown?.Told() ?? "";
		if ( picked is null && shown is not null ) list.ScrollTo( shown );
	}

	void PaintRow( VirtualWidget item )
	{
		if ( item.Object is not Decision d ) return;
		var on = d == (picked ?? rows.LastOrDefault());
		Paint.ClearPen();
		Paint.SetBrush( on ? Theme.Primary.WithAlpha( 0.6f ) : item.Hovered ? Color.White.WithAlpha( 0.06f ) : Color.Transparent );
		Paint.DrawRect( item.Rect, 3 );
		var r = item.Rect.Shrink( 6, 0 );
		Paint.SetDefaultFont( 8 );
		void Write( float left, float width, string text, Color color, TextFlag flag = TextFlag.LeftCenter )
		{
			Paint.SetPen( color );
			Paint.DrawText( new Rect( r.Left + left, r.Top, width, r.Height ), text, flag );
		}
		var soft = on ? Color.White : Theme.TextLight;
		Write( 0, 44, $"{d.Episode}.{d.Number}", soft );
		Write( 46, 38, Run.Clock( d.Time ), soft );
		Write( 86, 56, d.Tag, on ? Color.White : d.Tag switch { "START" => Theme.Green, "SWITCH" => Theme.Yellow, _ => Theme.TextLight } );
		Write( 144, Math.Max( 20, r.Width - 184 ), d.Chosen, on || d.Changed ? Color.White : Theme.Text );
		Write( r.Width - 36, 36, $"{d.Chance * 100:0}%", soft, TextFlag.RightCenter );
	}

	public override void OnDestroyed()
	{
		base.OnDestroyed();
		if ( Shown == this ) Shown = null;
	}
}
