using System;
using Sandbox.UI;

/// <summary>A small course built over whatever scene is played (the Player Controller template's, for the tests): a wall
/// with a coin behind it, a lever that opens a gate (Use), and a HUD with a button.</summary>
public sealed class TestCourse : GameObjectSystem<TestCourse>
{
	private bool built;

	public TestCourse( Scene scene ) : base( scene ) => Listen( Stage.StartUpdate, 0, Build, "Build" );

	private void Build()
	{
		if ( built || Scene.IsEditor || !Game.IsPlaying ) return;
		built = true;
		Block( "Wall", new Vector3( 110, 0, 60 ), new Vector3( 20, 260, 120 ), Color.Orange );
		var coin = Block( "Coin", new Vector3( 175, 0, 30 ), new Vector3( 16, 16, 16 ), Color.Yellow, true );
		coin.AddComponent<Coin>();
		coin.Tags.Add( "coin" );
		var gate = Block( "Gate", new Vector3( -200, 200, 60 ), new Vector3( 100, 10, 120 ), Color.Red );
		var lever = Block( "Lever", new Vector3( 40, -240, 40 ), new Vector3( 20, 20, 80 ), Color.Green );
		lever.AddComponent<Lever>().Gate = gate;
		Block( "Trouble", new Vector3( -120, -200, 30 ), new Vector3( 20, 20, 60 ), Color.Blue ).AddComponent<Trouble>();
		// a yard off to the left: a ramp and stairs up to one deck, and a wall with a doorway
		Block( "Yard", new Vector3( -100, 700, -5 ), new Vector3( 1400, 800, 10 ), Color.White );
		var ramp = Block( "Ramp", new Vector3( 0, 700, 0 ), new Vector3( 200, 80, 4 ), Color.Cyan );
		ramp.WorldRotation = Rotation.FromPitch( -25 );
		ramp.WorldPosition = new Vector3( MathF.Cos( 25f.DegreeToRadian() ) * 100, 700, MathF.Sin( 25f.DegreeToRadian() ) * 100 - 2 );
		var top = MathF.Sin( 25f.DegreeToRadian() ) * 200;
		Block( "Deck", new Vector3( 281, 780, top / 2 ), new Vector3( 200, 320, top ), Color.White );
		for ( var i = 0; i < 10; i++ )
			Block( "Stair", new Vector3( 181 - (9 - i) * 14 - 7, 880, top * (i + 1) / 20 ), new Vector3( 14, 80, top * (i + 1) / 10 ), Color.Gray );
		Block( "DoorwayLeft", new Vector3( -480, 805, 60 ), new Vector3( 10, 150, 120 ), Color.Magenta );
		Block( "DoorwayRight", new Vector3( -480, 595, 60 ), new Vector3( 10, 150, 120 ), Color.Magenta );
		var hud = new GameObject( true, "Hud" );
		hud.AddComponent<ScreenPanel>();
		hud.AddComponent<Hud>();
		hud.AddComponent<Extras>();
	}

	static GameObject Block( string name, Vector3 at, Vector3 size, Color color, bool trigger = false )
	{
		var go = new GameObject( true, name ) { WorldPosition = at, WorldScale = size / 50f };
		var r = go.AddComponent<ModelRenderer>();
		r.Model = Model.Load( "models/dev/box.vmdl" );
		r.Tint = color;
		var c = go.AddComponent<BoxCollider>();
		c.Scale = 50;
		c.IsTrigger = trigger;
		return go;
	}
}

public sealed class Coin : Component, Component.ITriggerListener
{
	private bool taken;  // (the player has two colliders: both come in)

	void ITriggerListener.OnTriggerEnter( Collider other )
	{
		if ( taken || other.GetComponentInParent<PlayerController>() is null ) return;
		taken = true;
		Scene.Get<Hud>().Score++;
		GameObject.Destroy();
	}
}

public sealed class Lever : Component, Component.IPressable
{
	[Property] public GameObject Gate { get; set; }
	public bool Pulled { get; private set; }

	bool IPressable.Press( IPressable.Event e )
	{
		Pulled = true;
		Gate?.Destroy();
		return true;
	}
}

/// <summary>Bugs on demand, for the detectors: the test calls these.</summary>
public sealed class Trouble : Component
{
	[Property, Range( 0, 1 )] public float Heat { get; set; }
	public int Ammo { get; set; } = 5;
	public int MaxAmmo { get; set; } = 10;

	public void Complain() => Log.Error( "Door 12 has no key" );
	public void Overfill() => (Heat, Ammo) = (3, 11);
	public void Fraction() => Scene.Get<Hud>().Extra = "12/10";
	public async void Fling()
	{
		await Task.DelaySeconds( 0.5f );
		Scene.Get<PlayerController>().WorldPosition = new Vector3( -100, 250, 5 ) + Vector3.Up * 600;
	}
	public async void Turn()
	{
		await Task.DelaySeconds( 0.2f );
		WorldRotation = Rotation.FromYaw( 45 );
		GetComponent<ModelRenderer>().Enabled = false;
	}
}

public sealed class Hud : PanelComponent
{
	public int Score { get; set; }
	public string Extra { get; set; } = "";
	public int Turns { get; set; }  // (frames the mouse wheel turned in: the test says whose turns come in)
	private int clicks;
	private Label score;
	private Button button;

	protected override void OnTreeFirstBuilt()
	{
		score = Panel.AddChild<Label>();
		score.Id = "Score";
		button = Panel.AddChild<Button>();
		button.Id = "Ring";
		button.Style.PointerEvents = PointerEvents.All;
		button.Style.Position = PositionMode.Absolute;
		(button.Style.Left, button.Style.Top, button.Style.Width, button.Style.Height) = (Length.Percent( 40 ), Length.Percent( 5 ), Length.Percent( 20 ), Length.Percent( 10 ));
		button.AddEventListener( "onclick", () => clicks++ );
	}

	protected override void OnUpdate()
	{
		if ( Input.MouseWheel != default ) Turns++;
		if ( score is null ) return;
		score.Text = $"Coins {Score}{(Extra == "" ? "" : " " + Extra)}";
		button.Text = clicks > 0 ? $"Rang {clicks}" : "Ring";
	}
}
