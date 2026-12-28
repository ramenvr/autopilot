// A finished run's recording in the panel: play and pause, a line to move along it, the time, and its folder. Nothing plays
// by itself: the video is opened at the first Play, and let go with the run it is of.

using Editor;
using Editor.Widgets;
using Sandbox;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace AutopilotSbox;

public sealed class RecordingPlayer : Widget
{
	public static RecordingPlayer Shown;  // (the panel's, for the live test)
	string path = "", problem = "";
	VideoWidget video;
	readonly Button play;
	readonly FloatSlider line;
	readonly Label time;
	readonly Layout screen;
	bool ended;

	public RecordingPlayer( Widget parent ) : base( parent )
	{
		Layout = Layout.Column();
		Layout.Spacing = 4;
		screen = Layout.AddColumn();
		var row = Layout.AddRow();
		row.Spacing = 6;
		play = row.Add( new Button( "Play recording", "play_arrow" ) { Clicked = Toggle } );
		line = row.Add( new FloatSlider( this ) { Minimum = 0, Maximum = 1, Visible = false }, 1 );
		line.OnValueEdited = () => To( line.Value );
		time = row.Add( new Label( "" ), 1 );
		row.Add( new Button( "", "folder_open" ) { ToolTip = "Show the recording in its folder", Clicked = () => EditorUtility.OpenFolder( Path.GetDirectoryName( path ) ) } );
		Visible = false;
		Shown = this;
	}

	public bool Playing => video?.Player is { IsPaused: false } && !ended;
	public float At => MathF.Min( video?.Player?.PlaybackTime ?? 0, Length );
	public float Length => video?.Player?.Duration ?? 0;
	public bool HasPicture => video?.Player is { Width: > 0 };

	/// <summary>The recording of the run now shown ("": it has none).</summary>
	public void Of( string file )
	{
		if ( file == path ) return;
		LetGo();
		(path, problem) = (file, "");
		Visible = file != "";
	}

	void LetGo()
	{
		video?.Destroy();
		video = null;
		ended = false;
	}

	public void Toggle()
	{
		if ( video is null ) { Open(); return; }
		if ( ended ) { ended = false; video.Player.Seek( 0 ); video.Player.Resume(); return; }
		video.Player.TogglePause();
	}

	public void To( float seconds )
	{
		if ( video is null ) return;
		ended = false;
		video.Player.Seek( Math.Clamp( seconds, 0, Length ) );
	}

	void Open()
	{
		// (the engine plays files of its own file systems only: the project's .sbox folder is one)
		var root = Path.Combine( Project.Current.GetRootPath(), ".sbox" );
		var inside = Path.GetRelativePath( root, path ).Replace( '\\', '/' );
		if ( !File.Exists( path ) ) { problem = "The recording is gone"; return; }
		if ( inside.StartsWith( ".." ) || Path.IsPathRooted( inside ) ) { EditorUtility.OpenFile( path ); return; }  // (in the computer's own player)
		video = screen.Add( new VideoWidget( this, null ) { FixedHeight = 200 } );
		video.Player.Repeat = false;
		video.Player.Muted = true;
		video.Player.Play( Editor.FileSystem.ProjectTemporary, "/" + inside );
	}

	[EditorEvent.Frame]
	public void Frame()
	{
		if ( path == "" || !Visible ) return;
		line.Visible = video is not null;
		play.Text = video is null ? "Play recording" : "";
		play.Icon = Playing ? "pause" : "play_arrow";
		time.Text = problem != "" ? problem : video is null ? "" : $"{Run.Clock( At )} / {Run.Clock( Length )}";
		if ( video is null || Length <= 0 ) return;
		// (the engine's clock runs on past the end, and its OnFinished can come after we have started again)
		if ( Playing && At >= Length ) { ended = true; video.Player.Pause(); }
		line.Maximum = Length;
		line.Value = At;
	}

	public override void OnDestroyed()
	{
		base.OnDestroyed();
		if ( Shown == this ) Shown = null;
	}
}
