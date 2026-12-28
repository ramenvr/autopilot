using System;
using Sandbox.UI;

/// <summary>What games do in other ways than the course: a menu of clickable panels, s&amp;box's own controls, a sign, a
/// tool in the hand, a world a script builds under one manager, and a sled a script moves. Built when the test asks.</summary>
public sealed class Extras : Component, Component.INetworkListener
{
	/// <summary>Scores and an achievement, as a game sends them; at once: without waiting for s&amp;box's next batch.</summary>
	public void Send( bool atOnce )
	{
		Sandbox.Services.Stats.SetValue( "best-time", atOnce ? 12.5 : 14 );
		Sandbox.Services.Stats.Increment( "coins", 2 );
		Sandbox.Services.Stats.Increment( "coins", 3 );
		if ( atOnce ) Sandbox.Services.Stats.Flush();
	}

	/// <summary>Whoever joins gets a body of their own; Forgetful leaves it there when they go.</summary>
	public bool Forgetful { get; set; }

	void INetworkListener.OnActive( Connection who )
	{
		if ( who == Connection.Local || GameObject.Name != "Hud" ) return;
		var guest = Piece( null, "Guest", new Vector3( 0, 120, 30 ), 40 );
		if ( Forgetful ) guest.Network.SetOrphanedMode( NetworkOrphaned.Host );
		guest.NetworkSpawn( who );
	}

	public string Said = "";
	public float StickX, StickY;
	public bool PadJump;
	/// <summary>The shortest and longest frame, and how many, since Mark.</summary>
	public float Shortest, Longest;
	public int Frames;
	public void Mark() => (Shortest, Longest, Frames) = (99, 0, 0);
	GameObject sled;

	public void Build()
	{
		var hud = new GameObject( true, "Menu" );
		hud.AddComponent<ScreenPanel>();
		hud.AddComponent<Menu>().Extras = this;

		// a manager with no body of its own, and a level under it with nothing to collide with
		var manager = new GameObject( true, "Manager" ) { WorldPosition = new Vector3( 0, -3000, 0 ) };
		manager.AddComponent<Extras>();
		var level = new GameObject( manager, true, "Level" );
		for ( var i = 0; i < 80; i++ ) Piece( level, "Tree", new Vector3( 300 + i / 10 * 60, -3000 + (i % 10 - 5) * 60, 30 ), 20 );
		sled = Piece( manager, "Sled", new Vector3( 100, -3000, 20 ), 30 );

		var sign = new GameObject( true, "Sign" ) { WorldPosition = new Vector3( 250, -3000, 60 ) };
		sign.AddComponent<TextRenderer>().Text = "Beware of trees";

		var player = Scene.Get<PlayerController>();
		Piece( player.GameObject, "Wrench", player.WorldPosition + new Vector3( 25, -25, 40 ), 6 );
	}

	static GameObject Piece( GameObject parent, string name, Vector3 at, float size )
	{
		var go = new GameObject( parent, true, name ) { WorldPosition = at, WorldScale = size / 50f };
		go.AddComponent<ModelRenderer>().Model = Model.Load( "models/dev/box.vmdl" );
		return go;
	}

	/// <summary>The camera looks over the manager's level.</summary>
	public bool Overlook { get; set; }

	protected override void OnUpdate()
	{
		(Shortest, Longest, Frames) = (MathF.Min( Shortest, Time.Delta ), MathF.Max( Longest, Time.Delta ), Frames + 1);
		(StickX, StickY) = (Input.GetAnalog( InputAnalog.LeftStickX ), Input.GetAnalog( InputAnalog.LeftStickY ));
		if ( Input.UsingController && Input.Pressed( "Jump" ) ) PadJump = true;
		if ( sled.IsValid() ) sled.WorldPosition += Vector3.Forward * 50 * Time.Delta;
		if ( !Overlook ) return;
		Scene.Get<PlayerController>().UseCameraControls = false;
		(Scene.Camera.WorldPosition, Scene.Camera.WorldRotation) = (new Vector3( 0, -3000, 80 ), Rotation.Identity);
	}
}

public sealed class Menu : PanelComponent
{
	public Extras Extras;

	protected override void OnTreeFirstBuilt()
	{
		var row = Panel.AddChild<Panel>( "row" );
		row.Style.PointerEvents = PointerEvents.All;
		Clicker( row, "Play", "play" );
		var volume = row.AddChild<Panel>( "volume" );
		volume.AddChild( new Label { Text = "Volume" } );
		Clicker( volume, "-", "quieter" );
		Clicker( volume, "+", "louder" );
		var off = Clicker( row, "Locked", "locked" );
		off.AddClass( "disabled" );
		row.AddChild( new Label { Text = "Just words" } );
		var check = row.AddChild<Checkbox>();
		(check.Id, check.ValueChanged) = ("Subtitles", on => Extras.Said = $"subtitles {on}");
		var flip = row.AddChild<SwitchControl>();
		(flip.Id, flip.OnValueChanged) = ("Vsync", on => Extras.Said = $"vsync {on}");
		var slider = new SliderControl( 0, 10, 1 ) { Id = "Brightness", OnValueChanged = v => Extras.Said = $"brightness {v}" };
		row.AddChild( slider );
		var drop = row.AddChild<DropDown>();
		(drop.Id, drop.Options) = ("Quality", new() { new Option( "Low", "low" ), new Option( "High", "high" ) });
		drop.ValueChanged = v => Extras.Said = $"quality {v}";
		var name = row.AddChild<TextEntry>();
		(name.Id, name.Placeholder, name.OnTextEdited) = ("Name", "Your name", t => Extras.Said = $"name {t}");
		row.AddChild( new Item { Id = "Sword" } ).AddChild( new Label { Text = "Sword" } );
		var bag = row.AddChild<Panel>( "bag" );
		bag.Id = "Bag";
		bag.AddChild( new Label { Text = "Bag" } );
		bag.AddEventListener( "ondrop", () => Extras.Said = "in the bag" );
	}

	Panel Clicker( Panel parent, string text, string says )
	{
		var p = parent.AddChild<Panel>( "clicker" );
		p.AddChild( new Label { Text = text } );
		p.AddEventListener( "onclick", () => Extras.Said = says );
		return p;
	}
}

/// <summary>Something that can be dragged.</summary>
public sealed class Item : Panel
{
	public override bool WantsDrag => true;
	protected override void OnDragStart( DragEvent e ) => e.StopPropagation();
}
