// The Autopilot panel (View > Autopilot): say what to test, watch the run, read its result; past runs; and how runs are
// paid for. It draws what Run and Service keep, and asks things of the brain through Run.

using Editor;
using Sandbox;
using System;
using System.Collections.Generic;
using System.Linq;

namespace AutopilotSbox;

[Dock( "Editor", "Autopilot", "smart_toy", DockArea.Right )]
public sealed class AutopilotPanel : Widget
{
	static readonly (string Id, string Label)[] agents = { ("opencode", "OpenCode"), ("claude", "Claude Code"), ("codex", "Codex") };
	static readonly (string Id, string Label)[] providers = { ("anthropic", "Anthropic"), ("openai", "OpenAI"), ("opencode", "OpenCode"), ("openrouter", "OpenRouter"), ("deepseek", "DeepSeek"), ("google", "Google") };

	enum Page { Test, Steps, History, Setup }

	readonly Dictionary<Page, Widget> pages = new();
	readonly Dictionary<Page, Button> tabs = new();
	Page page;
	bool offered;  // (the setup was shown by itself once: not again when the person leaves it)
	int drawn = -1;
	bool wasConnected;
	string opened = "";

	// test
	TextEdit prompt;
	LineEdit steer;
	ComboBox minutes, model;
	Button run, explore, stop, report, close, start, redirect, install, forget, reallyForget, keepMemory;
	Label status, live, result, used, account, memory;
	RecordingPlayer recording;
	ScrollArea feed;
	string modelsShown = "";
	// history
	ScrollArea past;
	// setup
	Label access, keysNow;
	Button signIn, signOut, cancel, useAura, useKeys;
	ComboBox agent, provider;
	LineEdit decisionKey, llmKey;
	Checkbox share, detectors;
	bool shareRead;
	TextEdit instructions, brief;
	Label notesSaid;
	Button saveNotes;
	string instructionsWere = "";
	int instructionsRead;

	public AutopilotPanel( Widget parent ) : base( parent )
	{
		MinimumWidth = 300;
		Layout = Layout.Column();
		Layout.Margin = 12;
		Layout.Spacing = 8;
		var bar = Layout.AddRow();
		bar.Spacing = 4;
		foreach ( var (p, label, icon) in new[] { (Page.Test, "Test", "play_arrow"), (Page.Steps, "Steps", "format_list_numbered"), (Page.History, "History", "history"), (Page.Setup, "Setup", "settings") } )
			tabs[p] = bar.Add( new Button( label, icon ) { Clicked = () => Go( p ) }, 1 );
		foreach ( var p in Enum.GetValues<Page>() )
		{
			pages[p] = Layout.Add( new Widget( this ) { Layout = Layout.Column() }, 1 );
			pages[p].Layout.Spacing = 8;
		}
		BuildTest( pages[Page.Test].Layout );
		pages[Page.Steps].Layout.Add( new StepsView( this ), 1 );
		past = pages[Page.History].Layout.Add( Scroll(), 1 );
		BuildSetup( pages[Page.Setup].Layout.Add( Scroll(), 1 ).Canvas.Layout );
		Go( Page.Test );
	}

	ScrollArea Scroll()
	{
		var area = new ScrollArea( this );
		area.Canvas = new Widget( area ) { Layout = Layout.Column() };
		area.Canvas.Layout.Spacing = 6;
		area.Canvas.Layout.Margin = new Sandbox.UI.Margin( 0, 0, 14, 0 );  // (the scroll bar's place)
		return area;
	}

	void BuildTest( Layout to )
	{
		to.Add( new Label.Subtitle( "What should Autopilot test?" ) );
		prompt = to.Add( new TextEdit( this ) { PlaceholderText = "The gate opens when you pull the lever", MinimumHeight = 70, MaximumHeight = 120 } );
		var picks = to.AddRow();
		picks.Spacing = 6;
		model = picks.Add( new ComboBox( this ) { ToolTip = "The model that plans the run" }, 1 );
		minutes = picks.Add( new ComboBox( this ) { ToolTip = "Time limit" } );
		foreach ( var m in new[] { 5, 10, 20, 30, 60 } ) minutes.AddItem( $"{m} min", selected: m == 10 );
		var row = to.AddRow();
		row.Spacing = 6;
		run = row.Add( new Button.Primary( "Run", "play_arrow" ) { Clicked = () => Run.Test( prompt.PlainText, Minutes ) }, 1 );
		explore = row.Add( new Button( "Explore", "explore" ) { ToolTip = "Play freely and look for bugs", Clicked = () => Run.Explore( Minutes ) }, 1 );
		stop = row.Add( new Button( "Stop", "stop" ) { Clicked = Run.Stop }, 1 );
		status = to.Add( new Label( "" ) { WordWrap = true } );
		start = to.Add( new Button( "Start the agent service", "power_settings_new" ) { Clicked = Service.Start } );
		install = to.Add( new Button( "", "download" ) { ToolTip = "Runs the installer in this project's Editor/Autopilot/agent_service, for your user only", Clicked = Service.Install } );
		live = to.Add( new Label( "" ) { WordWrap = true, Color = Theme.Green } );
		row = to.AddRow();
		row.Spacing = 6;
		steer = row.Add( new LineEdit( this ) { PlaceholderText = "Give the run a hint, then press Enter" }, 1 );
		steer.ReturnPressed += () => Steer( false );
		redirect = row.Add( new Button( "Redirect", "alt_route" ) { ToolTip = "End this attempt now, and go by these words instead", Clicked = () => Steer( true ) } );
		result = to.Add( new Label( "" ) { WordWrap = true } );
		used = to.Add( new Label( "" ) { WordWrap = true, Color = Theme.TextLight } );
		recording = to.Add( new RecordingPlayer( this ) );
		feed = to.Add( Scroll(), 1 );
		var after = to.AddRow();
		after.Spacing = 6;
		report = after.Add( new Button( "Open report folder", "folder_open" ) { Clicked = () => EditorUtility.OpenFolder( Run.ReportDir ) }, 1 );
		close = after.Add( new Button( "Clear", "close" ) { Clicked = () => Run.Show( "", "" ) } );
		account = to.Add( new Label( "" ) { WordWrap = true, Color = Theme.TextLight } );
	}

	void BuildSetup( Layout to )
	{
		access = to.Add( new Label( "" ) { WordWrap = true } );
		share = to.Add( new Checkbox( "Share runs with Ramen to improve Autopilot" ) );
		to.Add( new Label.Subtitle( "Run on an Aura plan" ) );
		var row = to.AddRow();
		row.Spacing = 6;
		signIn = row.Add( new Button( "Sign in to Aura", "login" ) { Clicked = Run.SignIn }, 1 );
		cancel = row.Add( new Button( "Cancel sign-in", "close" ) { Clicked = Run.CancelSignIn }, 1 );
		signOut = row.Add( new Button( "Sign out", "logout" ) { Clicked = Run.SignOut }, 1 );
		useAura = row.Add( new Button.Primary( "Use Aura", "check" ) { Clicked = () => Save( true ) }, 1 );
		to.Add( new Label.Subtitle( "Or on your own keys" ) );
		keysNow = to.Add( new Label( "" ) { WordWrap = true, Color = Theme.TextLight } );
		row = to.AddRow();
		row.Spacing = 6;
		agent = row.Add( new ComboBox( this ) { ToolTip = "Coding agent" }, 1 );
		foreach ( var (_, label) in agents ) agent.AddItem( label );
		provider = row.Add( new ComboBox( this ) { ToolTip = "Whose language model OpenCode uses (Claude Code: Anthropic, Codex: OpenAI)" }, 1 );
		foreach ( var (_, label) in providers ) provider.AddItem( label );
		decisionKey = to.Add( new LineEdit( this ) { PlaceholderText = "Decision model key, from typesafe.ai (shown as you type)" } );
		llmKey = to.Add( new LineEdit( this ) { PlaceholderText = "Language model key (shown as you type)" } );
		useKeys = to.Add( new Button( "Use my keys", "key" ) { Clicked = () => Save( false ) } );
		to.AddSpacingCell( 8 );
		detectors = to.Add( new Checkbox( "Bug detectors" ) { ToolTip = "Watch for errors, falls, teleports and the like while the game plays" } );
		detectors.Clicked = () => Run.SetDetectors( detectors.Value );
		to.Add( new Label.Subtitle( "About this game" ) );
		to.Add( new Label( "How to play it: what to avoid, the steps for basic things" ) { WordWrap = true } );
		instructions = to.Add( new TextEdit( this ) { PlaceholderText = "Press Play on the title screen first. The ladder is behind the house.", MinimumHeight = 64, MaximumHeight = 90 } );
		to.Add( new Label( "How it is meant to work: Explore reports what goes against it" ) { WordWrap = true } );
		brief = to.Add( new TextEdit( this ) { PlaceholderText = "Gems are worth 5 coins. Falling costs a life.", MinimumHeight = 64, MaximumHeight = 90 } );
		brief.PlainText = Run.Brief;
		saveNotes = to.Add( new Button( "Save", "save" ) { Clicked = SaveNotes } );
		notesSaid = to.Add( new Label( "" ) { WordWrap = true, Color = Theme.TextLight } );
		to.Add( new Label.Subtitle( "Memory" ) );
		memory = to.Add( new Label( "" ) { WordWrap = true, ToolTip = "What the agent keeps of this game between runs: its earlier runs, its notes, what it built to play it. Later runs are faster and better for it." } );
		row = to.AddRow();
		row.Spacing = 6;
		forget = row.Add( new Button( "Reset memory", "delete" ) { Clicked = () => AskForget( true ) }, 1 );
		reallyForget = row.Add( new Button( "Yes, forget this game", "delete" ) { Clicked = () => { AskForget( false ); Run.Forget(); } }, 1 );
		keepMemory = row.Add( new Button( "Cancel", "close" ) { Clicked = () => AskForget( false ) }, 1 );
		AskForget( false );
		to.AddStretchCell();
	}

	void AskForget( bool ask )
	{
		forget.Visible = !ask;
		reallyForget.Visible = keepMemory.Visible = ask;
	}

	void SaveNotes()
	{
		Run.Brief = brief.PlainText;
		notesSaid.Text = "Saved";
		if ( instructions.PlainText != instructionsWere ) { notesSaid.Text = "Saving"; Run.Instruct( instructions.PlainText, instructionsWere ); }
	}

	/// <summary>What the brain's file says now, put in the box, unless the person has typed something else there.</summary>
	void DrawNotes()
	{
		instructions.Enabled = saveNotes.Enabled = Run.Welcomed && Run.CanInstruct;
		if ( instructionsRead == Run.InstructionsRead ) return;
		instructionsRead = Run.InstructionsRead;
		var typed = instructions.PlainText;
		if ( typed == instructionsWere || typed.Trim() == Run.Instructions ) instructions.PlainText = Run.Instructions;
		instructionsWere = Run.Instructions;
		notesSaid.Text = Run.InstructionsProblem != "" ? $"The instructions weren't saved: {Run.InstructionsProblem}" : notesSaid.Text == "Saving" ? "Saved" : notesSaid.Text;
	}

	void Steer( bool anew )
	{
		Run.Steer( steer.Text, anew );
		steer.Text = "";
	}

	int Minutes => int.TryParse( (minutes.CurrentText ?? "").Split( ' ' )[0], out var m ) ? m : 10;

	void Save( bool aura )
	{
		Run.SaveSetup( aura, agents[Math.Max( 0, agent.CurrentIndex )].Id, providers[Math.Max( 0, provider.CurrentIndex )].Id, decisionKey.Text, llmKey.Text, share.Value );
		(decisionKey.Text, llmKey.Text) = ("", "");
		Go( Page.Test );
	}

	void Go( Page to )
	{
		page = to;
		foreach ( var (p, widget) in pages ) widget.Visible = p == to;
		foreach ( var (p, tab) in tabs ) tab.Enabled = p != to;
		if ( to == Page.History ) DrawHistory();
		drawn = -1;
	}

	void DrawHistory()
	{
		var to = past.Canvas.Layout;
		to.Clear( true );
		var runs = Run.History();
		if ( runs.Count == 0 ) to.Add( new Label( "No finished runs in this project yet" ) );
		foreach ( var (folder, title, told) in runs )
		{
			to.Add( new Label( title ) { WordWrap = true } );
			var row = to.AddRow();
			row.Spacing = 6;
			var lines = told.Split( '\n' );
			row.Add( new Label( lines[0] + (lines.Length > 1 ? "\n" + (lines[1].Length > 140 ? lines[1][..140] + "…" : lines[1]) : "") ) { WordWrap = true, Color = Theme.TextLight }, 1 );
			row.Add( new Button( "Show", "visibility" ) { Enabled = !Run.Active, Clicked = () => { Run.Show( told, folder ); Go( Page.Test ); } } );
		}
		to.AddStretchCell();
	}

	[EditorEvent.Frame]
	public void Refresh()
	{
		if ( !Visible ) return;
		Service.Wanted();
		if ( Run.Active ) live.Text = $"{Run.Clock( Run.Seconds )}{(Run.Stage != "" ? "  " + Run.Stage : "")}{(Run.Used != "" ? "\n" + Run.Used : "")}";
		if ( drawn == Run.Version && wasConnected == Run.Welcomed ) return;
		(drawn, wasConnected) = (Run.Version, Run.Welcomed);
		if ( Run.NeedsSetup && Run.Welcomed && !offered ) { offered = true; Go( Page.Setup ); }
		if ( page == Page.Test ) DrawTest();
		else if ( page == Page.Setup ) DrawSetup();
		drawn = Run.Version;
		if ( Run.SignInUrl == opened ) return;
		opened = Run.SignInUrl;
		if ( opened.StartsWith( "https://" ) ) EditorUtility.OpenFile( opened );
	}

	void DrawTest()
	{
		var ready = Run.Welcomed && !Run.NeedsSetup && !Run.NeedsSignIn;
		run.Enabled = explore.Enabled = ready;
		run.Visible = explore.Visible = minutes.Visible = !Run.Active;
		stop.Visible = live.Visible = Run.Active;
		stop.Enabled = Run.Welcomed;
		steer.Visible = Run.Active && Run.CanSteer;
		redirect.Visible = steer.Visible && Run.CanRedirect;
		status.Text = Run.Problem != "" ? Run.Problem : Run.Welcomed ? Run.NeedsSetup ? "Choose how runs are paid for, in Setup" : Run.NeedsSignIn ? "Sign in to Aura, in Setup" : Run.Status != "" ? Run.Status : "Ready"
			: Service.Now switch
			{
				Service.State.Starting => "Starting the agent service",
				Service.State.Installing => "Installing the agent service: this takes a few minutes the first time",
				Service.State.NotInstalled => $"The agent service wasn't installed. The installer's log: {Service.LogPath}",
				Service.State.NotFound when Service.CanInstall => "The agent service, which plays the game, isn't installed on this computer yet",
				Service.State.NotFound => "Autopilot isn't installed on this computer, or this project doesn't know where: run plugin/sbox/install.py again",
				Service.State.Failed => $"The agent service didn't start. Its log: {Service.LogPath}",
				_ => Service.OwnPort ? "Not connected. Start the agent service on this project's own port (.sbox/autopilot_port)" : "Not connected",
			};
		start.Visible = !Run.Welcomed && Service.Now is not (Service.State.Starting or Service.State.Installing or Service.State.NotInstalled) && !Service.OwnPort && !(Service.CanInstall && !Service.Installed);
		install.Visible = !Run.Active && Service.Now is not (Service.State.Starting or Service.State.Installing) && Service.CanInstall;
		install.Text = Service.Installed ? "Install this version of the agent service" : "Install the agent service";
		// (a long summary goes on in the list under it)
		var said = Run.Summary.Split( '\n', 3 );
		result.Text = string.Join( "\n", said.Take( 2 ) ) + (Run.NoRecording != "" ? $"\nNo recording: {Run.NoRecording}" : "");
		recording.Of( Run.Recording );
		used.Text = Run.UsedInWords();
		used.Visible = !Run.Active && used.Text != "";
		result.Visible = Run.Summary != "";
		report.Visible = Run.ReportDir != "";
		close.Visible = !Run.Active && Run.Summary != "";
		account.Text = Run.Account;
		account.Visible = Run.Welcomed && Run.Account != "";
		DrawModels();
		var to = feed.Canvas.Layout;
		to.Clear( true );
		void Heading( string text ) => to.Add( new Label.Subtitle( text ) );
		void Line( string text, Color color ) => to.Add( new Label( text ) { WordWrap = true, TextSelectable = true, Color = color } );
		if ( !Run.Active && said.Length > 2 ) Line( said[2].Trim(), Theme.Text );
		if ( !Run.Active && Run.Points.Count > 0 )
		{
			Heading( "What it found" );
			foreach ( var point in Run.Points ) Line( point, point.StartsWith( "[HIGH" ) || point.StartsWith( "[MEDIUM" ) ? Theme.Yellow : Theme.Text );
		}
		if ( Run.Findings.Count > 0 )
		{
			Heading( "What the engine's checks found" );
			foreach ( var f in Run.Findings )
			{
				Line( $"{f.Summary}{(f.Count > 1 ? $" ({f.Count} times)" : "")}", f.NotABug ? Theme.TextLight : Theme.Yellow );
				if ( f.NotABug ) Line( "Not a bug: not reported again in this project", Theme.TextLight );
				else if ( f.Signature != "" && Run.Welcomed ) to.AddRow().Add( new Button( "Not a bug", "do_not_disturb_on" ) { ToolTip = "Stop reporting this in this project", Clicked = () => Run.NotABug( f.Signature ) } );
			}
		}
		if ( Run.Feed.Count > 0 && (Run.Findings.Count > 0 || !Run.Active && Run.Points.Count > 0) ) Heading( "What it did" );
		// (while it plays the last thing it did comes first)
		foreach ( var (kind, text) in Run.Active ? Run.Feed.TakeLast( 60 ).Reverse() : Run.Feed.TakeLast( 60 ) ) to.Add( new Label( text ) { WordWrap = true, Color = kind == "finding" ? Theme.Yellow : Theme.TextLight } );
		to.AddStretchCell();
	}

	void DrawModels()
	{
		var (all, chosen) = Run.Models();
		model.Visible = !Run.Active && all.Length > 0;
		var shown = string.Join( "\n", all.Select( m => $"{m}" ) ) + chosen;
		if ( shown == modelsShown ) return;
		modelsShown = shown;
		model.Clear();
		foreach ( var m in all ) model.AddItem( m.Label, onSelected: () => { if ( m.Playable ) Run.Pick( m ); }, selected: m == chosen, enabled: m.Playable );
	}

	void DrawSetup()
	{
		DrawNotes();
		memory.Text = Run.Forgetting ? "Resetting" : Run.Forgot != "" ? $"{Run.Forgot}. Now: {Run.Memory}" : !Run.Welcomed || Run.Memory == "" ? "Not known until the agent service is connected" : $"What it remembers of this game: {Run.Memory}";
		forget.Enabled = reallyForget.Enabled = Run.Welcomed && !Run.Active && !Run.Forgetting && Run.Memory != "";
		var a = Run.AccountFrame;
		var can = Run.Welcomed && Run.CanAccount && !Run.Active;
		var signedIn = a is not null && Ops.Bool( a, "signed_in" );
		var waiting = Run.SignInUrl != "";
		access.Text = !Run.Welcomed ? "Not connected to the agent service yet" : waiting ? "Finish signing in in your browser" : Run.Account;
		signIn.Visible = !signedIn && !waiting;
		cancel.Visible = waiting;
		signOut.Visible = signedIn;
		useAura.Enabled = can && signedIn;
		foreach ( var b in new Widget[] { signIn, signOut, useKeys, agent, provider, decisionKey, llmKey, share } ) b.Enabled = can;
		detectors.Value = Run.DetectorsOn;
		detectors.Enabled = Run.Welcomed && Run.CanDetect;
		if ( a is null ) return;
		string Key( string which ) => a["keys"] is System.Text.Json.Nodes.JsonObject k && Ops.Str( k, which ) is { Length: > 0 } masked ? masked : "none";
		keysNow.Text = $"Kept now: decision model {Key( "decision" )}, language model {Key( "llm" )}. A key left empty stays as it is.";
		if ( shareRead ) return;
		shareRead = true;  // (from here on they are the person's to change)
		share.Value = Run.Shares;
		agent.CurrentIndex = Math.Max( 0, Array.FindIndex( agents, x => x.Id == Ops.Str( a, "coding_agent" ) ) );
		provider.CurrentIndex = Math.Max( 0, Array.FindIndex( providers, x => x.Id == Ops.Str( a, "llm_provider" ) ) );
	}
}
