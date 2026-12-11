// Automation tests of the run box's Model dropdown (Session Frontend > Automation: AutopilotPlaytest.RunChoices): the
// account frame's run_choices read, the entry the run box starts on, and what a run sends. The frames are
// the agent service's (autopilot/run_choice.py; tests/test_run_choice.py has them).

#include "Misc/AutomationTest.h"
#include "PlaytestAccount.h"
#include "PlaytestJson.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace
{
	/** Through Aura with Aura's list: Autopilot's own first, Auto, a Claude model, an OpenAI one, a greyed one. */
	const TCHAR* AuraListFrame = TEXT("{\"type\": \"account\", \"mode\": \"aura\", \"signed_in\": true, \"run_choices\": {"
		"\"agents\": [{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Autopilot's own (Claude Opus 5.5)\", \"own\": true}]}],"
		"\"models\": ["
		"{\"id\": \"claude-opus-5-5\", \"label\": \"Autopilot's own (Claude Opus 5.5)\", \"agents\": [\"claude\"], \"playable\": true, \"own\": true},"
		"{\"id\": \"auto\", \"label\": \"Auto\", \"agents\": [\"opencode\", \"claude\"], \"playable\": true},"
		"{\"id\": \"opus-5.5\", \"label\": \"Claude Opus 5.5\", \"agents\": [\"claude\"], \"playable\": true, \"cost_multiplier\": 3},"
		"{\"id\": \"gpt-6.1-sol\", \"label\": \"GPT-6.1 Sol\", \"agents\": [\"codex\"], \"playable\": true, \"cost_multiplier\": 1.5},"
		"{\"id\": \"grok-9\", \"label\": \"Grok 9\", \"agents\": [], \"playable\": false, \"reason\": \"not available for Autopilot runs yet\"}],"
		"\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\", \"own\": true}}}");

	/** Through Aura before Aura's list came (or with none): the one item, Autopilot's own model. */
	const TCHAR* AuraOneItemFrame = TEXT("{\"type\": \"account\", \"mode\": \"aura\", \"signed_in\": true, \"run_choices\": {"
		"\"agents\": [{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]}],"
		"\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\"}}}");

	/** Own keys, two agents on Anthropic's key, nothing remembered. */
	const TCHAR* OwnKeysFrame = TEXT("{\"type\": \"account\", \"mode\": \"own_keys\", \"run_choices\": {\"agents\": ["
		"{\"id\": \"opencode\", \"label\": \"OpenCode\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]},"
		"{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]}],"
		"\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\"}}}");

	FPlaytestAccount Read(const TCHAR* Text)
	{
		FPlaytestAccount Account;
		PlaytestAccount::ParseAccount(PlaytestJson::Parse(Text), Account);
		return Account;
	}

	FPlaytestRunPick Pick(const TCHAR* Agent, const TCHAR* Model, bool bOwn = false)
	{
		FPlaytestRunPick P;
		P.Agent = Agent;
		P.Model = Model;
		P.bOwn = bOwn;
		return P;
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FPlaytestRunChoicesReadTest, "AutopilotPlaytest.RunChoices.Read",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)

bool FPlaytestRunChoicesReadTest::RunTest(const FString& Parameters)
{
	// An older agent service (or Aura's own plugin's connection): nothing offered, no dropdown
	TestFalse(TEXT("no run_choices: not offered"), Read(TEXT("{\"type\": \"account\", \"mode\": \"own_keys\"}")).RunChoices.bOffered);

	// Aura's list: its order, Autopilot's own first; greyed with why; Auto's agents all kept
	const FPlaytestRunChoices Aura = Read(AuraListFrame).RunChoices;
	TestTrue(TEXT("offered"), Aura.bOffered);
	TestTrue(TEXT("Aura's list"), Aura.bAuraList);
	TestFalse(TEXT("no --model"), Aura.bCommandLine);
	if (TestEqual(TEXT("five entries"), Aura.Items.Num(), 5))
	{
		TestTrue(TEXT("own first"), Aura.Items[0].bOwn && Aura.Items[0].Model == TEXT("claude-opus-5-5"));
		TestEqual(TEXT("own's label"), Aura.Items[0].Label, FString(TEXT("Autopilot's own (Claude Opus 5.5)")));
		TestEqual(TEXT("Auto sent with its first agent"), Aura.Items[1].Agent, FString(TEXT("opencode")));
		TestEqual(TEXT("Auto's agents"), Aura.Items[1].Agents.Num(), 2);
		TestFalse(TEXT("Aura's entries aren't own"), Aura.Items[2].bOwn);
		TestFalse(TEXT("greyed"), Aura.Items[4].bPlayable);
		TestEqual(TEXT("why"), Aura.Items[4].Reason, FString(TEXT("not available for Autopilot runs yet")));
	}
	TestTrue(TEXT("chosen: own"), Aura.Chosen.IsSet() && Aura.Chosen.bOwn);

	// Through Aura with no list: the one item is Autopilot's own (its pair asks Aura for no model)
	const FPlaytestRunChoices One = Read(AuraOneItemFrame).RunChoices;
	TestFalse(TEXT("one item: no list"), One.bAuraList);
	TestTrue(TEXT("one item: own"), One.Items.Num() == 1 && One.Items[0].bOwn && One.Chosen.bOwn);

	// Own keys: each agent's models, named with the agent when more than one is offered; never own
	const FPlaytestRunChoices Own = Read(OwnKeysFrame).RunChoices;
	if (TestEqual(TEXT("own keys: two entries"), Own.Items.Num(), 2))
	{
		TestEqual(TEXT("labelled with the agent"), Own.Items[0].Label, FString(TEXT("Claude Opus 5.5 · OpenCode")));
		TestFalse(TEXT("not own"), Own.Items[0].bOwn || Own.Chosen.bOwn);
	}

	// serve's --model said; a list too long is cut; entries without an id are skipped
	TestTrue(TEXT("command_line"), Read(TEXT("{\"type\": \"account\", \"mode\": \"own_keys\", \"run_choices\": {\"agents\": [], \"chosen\": null, \"command_line\": true}}"))
		.RunChoices.bCommandLine);
	FString Long = TEXT("{\"type\": \"account\", \"mode\": \"aura\", \"run_choices\": {\"agents\": [], \"models\": [{\"label\": \"no id\"}");
	for (int32 i = 0; i < PlaytestAccount::MaxRunModels + 10; ++i)
	{
		Long += FString::Printf(TEXT(", {\"id\": \"m%d\", \"agents\": [\"claude\"], \"playable\": true}"), i);
	}
	Long += TEXT("], \"chosen\": null}}");
	const FPlaytestRunChoices Cut = Read(*Long).RunChoices;
	TestEqual(TEXT("cut"), Cut.Items.Num(), PlaytestAccount::MaxRunModels);
	TestEqual(TEXT("no id: skipped"), Cut.Items.Num() > 0 ? Cut.Items[0].Model : FString(), FString(TEXT("m0")));
	TestFalse(TEXT("chosen null: unset"), Cut.Chosen.IsSet());
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FPlaytestRunChoicesOrderTest, "AutopilotPlaytest.RunChoices.Order",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)

bool FPlaytestRunChoicesOrderTest::RunTest(const FString& Parameters)
{
	FPlaytestRunChoices Aura = Read(AuraListFrame).RunChoices;
	bool bMissing = false;
	// Nothing kept for this project: the agent service's choice (own, as before the list)
	TestEqual(TEXT("no project pick: chosen"), PlaytestAccount::StartRunModel(Aura, FPlaytestRunPick(), false, bMissing), 0);
	TestFalse(TEXT("nothing missing"), bMissing);
	// This project's pick wins over the machine's
	TestEqual(TEXT("project pick"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("claude"), TEXT("opus-5.5")), false, bMissing), 2);
	// Auto kept with another of its agents is still Auto
	TestEqual(TEXT("Auto by any of its agents"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("claude"), TEXT("auto")), false, bMissing), 1);
	// Own and one of Aura's with one id are told apart by the own flag
	TestEqual(TEXT("own flag counts"), PlaytestAccount::FindRunModel(Aura, Pick(TEXT("claude"), TEXT("claude-opus-5-5"), false)), (int32)INDEX_NONE);
	// A greyed one is never started on
	TestEqual(TEXT("greyed: chosen"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("opencode"), TEXT("grok-9")), false, bMissing), 0);
	TestTrue(TEXT("greyed: missing"), bMissing);
	// Not listed now (an older list, or the list not come yet): the agent service's choice, said at Run
	TestEqual(TEXT("unlisted: chosen"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("opencode"), TEXT("gone-model")), false, bMissing), 0);
	TestTrue(TEXT("unlisted: missing"), bMissing);
	const FPlaytestRunChoices One = Read(AuraOneItemFrame).RunChoices;
	TestEqual(TEXT("before the list: own"), PlaytestAccount::StartRunModel(One, Pick(TEXT("claude"), TEXT("opus-5.5")), false, bMissing), 0);
	TestTrue(TEXT("before the list: missing"), bMissing);
	TestEqual(TEXT("own kept before the list is own with it"), PlaytestAccount::StartRunModel(Aura, PlaytestAccount::PickOf(One.Items[0]), false, bMissing), 0);
	TestFalse(TEXT("own kept: not missing"), bMissing);
	// Autopilot's own kept, its model changed since (AUTOPILOT_MODEL, --model): still the own entry, as the agent service reads it
	TestEqual(TEXT("own kept, another id now: own"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("claude"), TEXT("an-older-own-id"), true), false, bMissing), 0);
	TestFalse(TEXT("own kept, another id now: not missing"), bMissing);
	TestEqual(TEXT("own kept, another id, no list: own"), PlaytestAccount::StartRunModel(One, Pick(TEXT("claude"), TEXT("an-older-own-id"), true), false, bMissing), 0);
	TestFalse(TEXT("own kept, another id, no list: not missing"), bMissing);
	// One of Aura's entries kept whose key is the own model's id, before the list: not offered now (said at Run), not own
	TestEqual(TEXT("an Aura key with own's id kept, no list: own shown"), PlaytestAccount::StartRunModel(One, Pick(TEXT("claude"), TEXT("claude-opus-5-5"), false), false, bMissing), 0);
	TestTrue(TEXT("an Aura key with own's id kept, no list: missing"), bMissing);
	// ... but one of Aura's entries is matched by its id
	TestEqual(TEXT("an Aura key kept, gone: missing"), PlaytestAccount::FindRunModel(Aura, Pick(TEXT("claude"), TEXT("an-older-own-id"), false)), (int32)INDEX_NONE);

	// serve's --model wins over this project's pick, not over a pick made in this run box
	Aura.bCommandLine = true;
	Aura.Chosen = Pick(TEXT("claude"), TEXT("claude-opus-5-5"), true);
	TestEqual(TEXT("--model over the project's pick"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("claude"), TEXT("opus-5.5")), false, bMissing), 0);
	TestFalse(TEXT("--model: the project's pick isn't missing"), bMissing);
	TestEqual(TEXT("the run box's pick over --model"), PlaytestAccount::StartRunModel(Aura, Pick(TEXT("claude"), TEXT("opus-5.5")), true, bMissing), 2);

	// Own keys: the agent counts
	const FPlaytestRunChoices Own = Read(OwnKeysFrame).RunChoices;
	TestEqual(TEXT("own keys: chosen"), PlaytestAccount::StartRunModel(Own, FPlaytestRunPick(), false, bMissing), 1);
	TestEqual(TEXT("own keys: project pick"), PlaytestAccount::StartRunModel(Own, Pick(TEXT("opencode"), TEXT("claude-opus-5-5")), false, bMissing), 0);
	TestEqual(TEXT("own keys: an agent not offered"), PlaytestAccount::StartRunModel(Own, Pick(TEXT("codex"), TEXT("gpt-6.1-sol")), false, bMissing), 1);
	TestTrue(TEXT("own keys: missing"), bMissing);

	// Nothing pickable
	FPlaytestRunChoices None;
	None.bOffered = true;
	TestEqual(TEXT("nothing to pick"), PlaytestAccount::StartRunModel(None, FPlaytestRunPick(), false, bMissing), (int32)INDEX_NONE);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FPlaytestRunChoicesFramesTest, "AutopilotPlaytest.RunChoices.Frames",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)

bool FPlaytestRunChoicesFramesTest::RunTest(const FString& Parameters)
{
	const FPlaytestRunChoices Aura = Read(AuraListFrame).RunChoices;
	TSharedRef<FJsonObject> Run = MakeShared<FJsonObject>();
	PlaytestAccount::AddRunPick(Run, Aura, Aura.Items[2]);
	bool bOwn = true;
	TestEqual(TEXT("agent"), Run->GetStringField(TEXT("agent")), FString(TEXT("claude")));
	TestEqual(TEXT("model: Aura's key"), Run->GetStringField(TEXT("model")), FString(TEXT("opus-5.5")));
	TestTrue(TEXT("own sent with Aura's list"), Run->TryGetBoolField(TEXT("own"), bOwn) && !bOwn);

	const FPlaytestRunChoices Own = Read(OwnKeysFrame).RunChoices;
	TSharedRef<FJsonObject> OwnRun = MakeShared<FJsonObject>();
	PlaytestAccount::AddRunPick(OwnRun, Own, Own.Items[0]);
	TestFalse(TEXT("own keys: no own field"), OwnRun->HasField(TEXT("own")));

	const FPlaytestRunChoices One = Read(AuraOneItemFrame).RunChoices;
	TSharedRef<FJsonObject> OneRun = MakeShared<FJsonObject>();
	PlaytestAccount::AddRunPick(OneRun, One, One.Items[0]);
	TestTrue(TEXT("no list: own sent"), OneRun->TryGetBoolField(TEXT("own"), bOwn) && bOwn);
	return true;
}

#endif
