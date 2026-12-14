import itertools
import queue
import unittest
from unittest import mock

import synthDrivers.autoTTS as driver
from synthDrivers.autoTTS import languageDetection
from synthDrivers.autoTTS.configManager import LanguageVoiceConfig, sharedConfig


class DriverPartitioningTests(unittest.TestCase):
	def setUp(self):
		self.oldLanguages = sharedConfig.languages
		self.oldDefault = sharedConfig.defaultLang
		self.oldEnabled = sharedConfig.enabled
		self.oldUnicodeDetection = sharedConfig.useUnicodeLanguageDetection
		self.oldSave = sharedConfig.save
		sharedConfig.save = lambda: None
		driver.LangChangeCommand = languageDetection.LangChangeCommand
		driver.IndexCommand = languageDetection.IndexCommand
		sharedConfig.defaultLang = "ur"
		sharedConfig.enabled = True
		sharedConfig.useUnicodeLanguageDetection = True
		sharedConfig.languages = {
			"ur": LanguageVoiceConfig("ur", synth="fake", voice="urdu"),
			"en": LanguageVoiceConfig("en", synth="fake", voice="english"),
		}
		self.synth = driver.SynthDriver.__new__(driver.SynthDriver)
		self.synth._voice = "ur"
		self.synth._isSpeaking = False
		self.synth._activeLanguage = "ur"
		self.synth._synth = None
		self.synth._synthCache = {}
		self.synth._usedSynths = []
		self.synth.speechQueue = queue.Queue()
		self.synth._availableVoicesCache = {"ur": object(), "en": object()}
		self.synth._markerCounter = itertools.count(1_500_000_000)
		self.synth._activeMarker = None
		self.synth._activeChunkId = 0
		self.synth._activeForwardIndices = set()
		self.synth.pumpSpeech = lambda: None

	def tearDown(self):
		sharedConfig.languages = self.oldLanguages
		sharedConfig.defaultLang = self.oldDefault
		sharedConfig.enabled = self.oldEnabled
		sharedConfig.useUnicodeLanguageDetection = self.oldUnicodeDetection
		sharedConfig.save = self.oldSave

	def drain(self):
		chunks = []
		while not self.synth.speechQueue.empty():
			chunks.append(self.synth.speechQueue.get_nowait())
		return chunks

	def test_recursive_auto_tts_child_is_rejected_before_construction(self):
		with mock.patch.object(driver, "_getSynthInstance") as constructor:
			self.assertIsNone(self.synth._getSynthByName("autoTTS"))
			constructor.assert_not_called()

	def test_language_chunks_remain_in_source_order(self):
		index = languageDetection.IndexCommand(7)
		self.synth.speak([index, "پہلے English بعد"])
		chunks = self.drain()
		self.assertEqual([lang for lang, sequence in chunks], ["ur", "en", "ur"])
		self.assertEqual(
			"".join(item for lang, sequence in chunks for item in sequence if isinstance(item, str)),
			"پہلے English بعد",
		)
		self.assertEqual(
			sum(isinstance(item, languageDetection.IndexCommand) for lang, sequence in chunks for item in sequence),
			1,
		)

	def test_different_prosody_requires_a_chunk_boundary(self):
		sharedConfig.languages["en"].voice = "urdu"
		sharedConfig.languages["en"].useCustomProsody = True
		sharedConfig.languages["en"].customRate = 70
		self.synth.speak(["پہلے English بعد"])
		self.assertEqual([lang for lang, sequence in self.drain()], ["ur", "en", "ur"])

	def test_private_marker_waits_for_done_before_finishing_a_chunk(self):
		class FakeSynth:
			supportedCommands = {languageDetection.IndexCommand}
			def __init__(self):
				self.sequence = None
			def speak(self, sequence):
				self.sequence = sequence

		fake = FakeSynth()
		self.synth._getSynth = lambda lang: fake
		self.synth.pumpSpeech = driver.SynthDriver.pumpSpeech.__get__(self.synth)
		self.synth.speechQueue.put(("ur", ["متن"]))
		self.synth.pumpSpeech()
		marker = self.synth._activeMarker
		self.assertTrue(self.synth._isSpeaking)
		self.synth._onSynthIndexReached(FakeSynth(), marker)
		self.assertTrue(self.synth._isSpeaking)
		self.synth._onSynthIndexReached(fake, marker)
		self.assertTrue(self.synth._isSpeaking)
		self.synth._onSynthDoneSpeaking(fake)
		self.assertFalse(self.synth._isSpeaking)

	def test_next_language_does_not_start_until_previous_synth_is_done(self):
		class FakeSynth:
			supportedCommands = {languageDetection.IndexCommand}
			def __init__(self, name):
				self.name = name
				self.sequences = []
			def speak(self, sequence):
				self.sequences.append(sequence)

		english = FakeSynth("espeak")
		urdu = FakeSynth("googleTtsForNvda")
		preparedLanguages = []
		def getSynth(lang):
			preparedLanguages.append(lang)
			return english if lang == "en" else urdu
		self.synth._getSynth = getSynth
		self.synth.pumpSpeech = driver.SynthDriver.pumpSpeech.__get__(self.synth)
		self.synth.speechQueue.put(("en", ["Rehan Malik "]))
		self.synth.speechQueue.put(("ur", ["آج کی آیت"] ))
		self.synth.pumpSpeech()

		marker = self.synth._activeMarker
		self.assertEqual(preparedLanguages, ["en", "ur"])
		self.synth._onSynthIndexReached(english, marker)
		self.assertEqual(len(urdu.sequences), 0)
		self.synth._onSynthDoneSpeaking(english)
		self.assertEqual(len(urdu.sequences), 1)

	def test_google_tts_uses_done_event_without_espeak_fallback(self):
		class FakeSynth:
			supportedCommands = {languageDetection.IndexCommand}
			name = "googleTtsForNvda"
			def __init__(self):
				self.sequences = []
			def speak(self, sequence):
				self.sequences.append(sequence)

		google = FakeSynth()
		self.synth._getSynth = lambda lang: google
		self.synth.pumpSpeech = driver.SynthDriver.pumpSpeech.__get__(self.synth)
		self.synth.speechQueue.put(("ur", ["مکمل اردو متن"]))
		self.synth.pumpSpeech()

		self.assertIsNone(self.synth._activeMarker)
		self.assertEqual(len(google.sequences), 1)
		self.assertFalse(any(isinstance(item, languageDetection.IndexCommand) for item in google.sequences[0]))
		self.synth._onSynthDoneSpeaking(google)
		self.assertFalse(self.synth._isSpeaking)

	def test_arbitrary_configured_bcp47_language_is_routable(self):
		sharedConfig.useUnicodeLanguageDetection = False
		sharedConfig.languages["sw-ke"] = LanguageVoiceConfig("sw-ke", synth="fake", voice="swahili")
		self.synth.speak([languageDetection.LangChangeCommand("sw-KE"), "Habari"])
		self.assertEqual([lang for lang, sequence in self.drain()], ["sw-ke"])

	def test_base_detector_tag_routes_to_configured_regional_profile(self):
		sharedConfig.languages = {
			"en": LanguageVoiceConfig("en", synth="eloquence", voice="english"),
			"ur-pk": LanguageVoiceConfig("ur-pk", synth="googleTtsForNvda", voice="ur-PK"),
		}
		sharedConfig.defaultLang = "en"
		self.synth._voice = "en"
		self.synth.speak([languageDetection.LangChangeCommand("ur"), "اردو متن"])
		chunks = self.drain()
		self.assertEqual([lang for lang, sequence in chunks], ["ur-pk"])
		self.assertEqual(sharedConfig.getLanguageConfig("ur").synth, "googleTtsForNvda")

	def test_settings_ring_never_creates_an_unconfigured_language(self):
		class FakeSynth:
			rate = 50
			pitch = 50
			volume = 100

		sharedConfig.languages["ur"].useCustomProsody = True
		self.synth._synth = FakeSynth()
		self.synth._isSpeaking = True
		self.synth._activeLanguage = "af"
		self.synth._set_rate(72)
		self.assertNotIn("af", sharedConfig.languages)
		self.assertEqual(sharedConfig.languages["ur"].customRate, 72)

	def test_ring_lists_only_configured_language_profiles(self):
		self.assertEqual(list(self.synth._getAvailableVoices()), ["en", "ur"])

	def test_base_profile_supports_regional_and_unconfigured_language_tags(self):
		sharedConfig.languages = {
			"en": LanguageVoiceConfig("en", synth="fake", voice="english"),
		}
		self.assertTrue(self.synth.languageIsSupported("en-US"))
		self.assertTrue(self.synth.languageIsSupported("en_GB"))
		self.assertTrue(self.synth.languageIsSupported("fr-FR"))
		self.assertTrue(self.synth.languageIsSupported(None))
		self.assertEqual(sharedConfig.getLanguageConfig("en-US").synth, "fake")

	def test_zero_profile_fallback_keeps_nvda_language_and_espeak_route_valid(self):
		sharedConfig.languages = {}
		self.synth._voice = "en"
		self.assertEqual(list(self.synth._getAvailableVoices()), ["en"])
		self.assertEqual(self.synth._get_language(), "en")
		self.assertTrue(self.synth.isSupported("voice"))

	def test_ring_edits_child_synth_when_custom_prosody_is_off(self):
		class FakeSynth:
			rate = 50

		fake = FakeSynth()
		self.synth._getSynth = lambda lang: fake
		self.synth._synthCache = {"fake": (fake, {"rate": 50})}
		self.synth._voice = "ur"
		self.synth._activeLanguage = "en"
		self.synth._set_rate(72)
		self.assertEqual(fake.rate, 72)
		self.assertEqual(self.synth._synthCache["fake"][1]["rate"], 72)
		self.assertFalse(sharedConfig.languages["ur"].useCustomProsody)
		self.assertEqual(sharedConfig.languages["ur"].customRate, -1)

	def test_ring_edits_only_profile_when_custom_prosody_is_on(self):
		class FakeSynth:
			pitch = 40

		fake = FakeSynth()
		sharedConfig.languages["ur"].useCustomProsody = True
		self.synth._getSynth = lambda lang: fake
		self.synth._synthCache = {"fake": (fake, {"pitch": 40})}
		self.synth._voice = "ur"
		self.synth._set_pitch(67)
		self.assertEqual(sharedConfig.languages["ur"].customPitch, 67)
		self.assertEqual(fake.pitch, 40)
		self.assertEqual(self.synth._synthCache["fake"][1]["pitch"], 40)

	def test_ring_uses_selected_profile_not_currently_speaking_language(self):
		class FakeSynth:
			def __init__(self, rate):
				self.rate = rate

		synths = {"ur": FakeSynth(61), "en": FakeSynth(79)}
		self.synth._getSynth = lambda lang: synths[lang]
		self.synth._voice = "ur"
		self.synth._activeLanguage = "en"
		self.synth._isSpeaking = True
		self.assertEqual(self.synth._get_rate(), 61)

	def test_load_settings_initializes_nvda_settings_ring(self):
		oldLoad = sharedConfig.load
		oldChangeVoice = driver.synthDriverHandler.changeVoice
		calls = []
		try:
			sharedConfig.load = lambda: None
			driver.synthDriverHandler.changeVoice = lambda synth, voice: calls.append((synth, voice))
			self.synth.loadSettings()
		finally:
			sharedConfig.load = oldLoad
			driver.synthDriverHandler.changeVoice = oldChangeVoice
		self.assertEqual(calls, [(self.synth, "ur")])


class CancelOnlyStopsUsedSynthsTests(unittest.TestCase):
	class FakeChild:
		def __init__(self):
			self.cancelled = 0
			self.spoken = []
			self.supportedCommands = set()
			self.supportedSettings = []

		def cancel(self):
			self.cancelled += 1

		def speak(self, seq):
			self.spoken.append(seq)

		def isSupported(self, setting):
			return False

	def makeDriver(self):
		synth = driver.SynthDriver.__new__(driver.SynthDriver)
		synth._voice = "en"
		synth._isSpeaking = False
		synth._activeLanguage = "en"
		synth._synth = None
		synth._synthCache = {}
		synth._usedSynths = []
		synth._preparedLangs = {}
		synth.speechQueue = queue.Queue()
		synth._activeMarker = None
		synth._activeChunkId = 0
		synth._activeForwardIndices = set()
		return synth

	def test_cancel_skips_idle_cached_synths(self):
		synth = self.makeDriver()
		idle, used = self.FakeChild(), self.FakeChild()
		synth._synthCache = {"idle": (idle, {}), "used": (used, {})}
		synth._markSynthUsed(used)
		synth._synth = used
		synth.cancel()
		self.assertEqual(idle.cancelled, 0)
		self.assertEqual(used.cancelled, 1)

	def test_used_synth_is_cancelled_once_then_forgotten(self):
		synth = self.makeDriver()
		child = self.FakeChild()
		synth._markSynthUsed(child)
		synth._markSynthUsed(child)
		synth.cancel()
		synth.cancel()
		self.assertEqual(child.cancelled, 1)
		self.assertEqual(synth._usedSynths, [])

	def test_active_synth_is_always_cancelled(self):
		synth = self.makeDriver()
		child = self.FakeChild()
		synth._synth = child
		synth._preparedLangs = {"fake": "en"}
		synth._continuityLang = "en"
		synth.cancel()
		self.assertEqual(child.cancelled, 1)
		# Stopping speech changes no voice setting, so the prepared voice is kept for the next
		# key; only the language a new utterance continues from is forgotten.
		self.assertIs(synth._synth, child)
		self.assertEqual(synth._preparedLangs, {"fake": "en"})
		self.assertIsNone(synth._continuityLang)

	def test_typing_prepares_the_voice_once(self):
		# NVDA cancels before echoing every typed key. Setting the voice up again each time
		# read every child setting and NVDA's config per key.
		saved = (sharedConfig.languages, sharedConfig.defaultLang)
		self.addCleanup(setattr, sharedConfig, "languages", saved[0])
		self.addCleanup(setattr, sharedConfig, "defaultLang", saved[1])
		sharedConfig.languages = {"en": LanguageVoiceConfig("en", synth="fake")}
		sharedConfig.defaultLang = "en"
		synth = self.makeDriver()
		synth._markerCounter = itertools.count(1_500_000_000)
		synth._doneSpeakingReceived = False
		child = self.FakeChild()
		child.name = "fake"
		synth._synthCache = {"fake": (child, {})}
		with mock.patch.object(synth, "_getChildSynthConfig", wraps=synth._getChildSynthConfig) as setup:
			for key in "abc":
				synth.cancel()
				synth.speak([driver.CharacterModeCommand(True), key, driver.CharacterModeCommand(False)])
		self.assertEqual(setup.call_count, 1)
		self.assertEqual(len(child.spoken), 3)

		# Setting the same voice up for another profile (the settings ring does) must not
		# leave the next English key on the fast path with Urdu settings.
		sharedConfig.languages["ur"] = LanguageVoiceConfig("ur", synth="fake")
		synth._getSynth("ur")
		self.assertEqual(synth._preparedLangs, {"fake": "ur"})

	def test_switching_voices_prepares_each_once(self):
		# List items alternate between Urdu (Google) and English (Eloquence) names. Each child
		# keeps its own settings, so switching back must not set it up again.
		saved = (sharedConfig.languages, sharedConfig.defaultLang)
		self.addCleanup(setattr, sharedConfig, "languages", saved[0])
		self.addCleanup(setattr, sharedConfig, "defaultLang", saved[1])
		sharedConfig.languages = {
			"en": LanguageVoiceConfig("en", synth="eloquence"),
			"ur": LanguageVoiceConfig("ur", synth="google"),
		}
		sharedConfig.defaultLang = "en"
		synth = self.makeDriver()
		english, urdu = self.FakeChild(), self.FakeChild()
		english.name, urdu.name = "eloquence", "google"
		synth._synthCache = {"eloquence": (english, {}), "google": (urdu, {})}
		with mock.patch.object(synth, "_getChildSynthConfig", return_value=None) as setup:
			for lang in ("en", "ur", "en", "ur", "en"):
				self.assertIs(synth._getSynth(lang), english if lang == "en" else urdu)
		self.assertEqual(setup.call_count, 2)
		synth._preparedLangs = {}  # what a settings change does
		with mock.patch.object(synth, "_getChildSynthConfig", return_value=None) as setup:
			synth._getSynth("en")
		self.assertEqual(setup.call_count, 1)

	def test_mixed_utterance_auto_splits_and_routes_to_distinct_synths(self):
		synth = self.makeDriver()
		synth._voice = "en"
		eloquence = self.FakeChild()
		eloquence.name = "eloquence"
		eloquence.supportedCommands = {languageDetection.IndexCommand}
		google = self.FakeChild()
		google.name = "googleTtsForNvda"
		google.supportedCommands = set()

		synth._synthCache["eloquence"] = (eloquence, {})
		synth._synthCache["googleTtsForNvda"] = (google, {})
		synth._getSynthByName = lambda name: eloquence if name == "eloquence" else google

		cfg_en = sharedConfig.getLanguageConfig("en")
		cfg_en.synth = "eloquence"
		cfg_en.voice = ""
		cfg_en.enabled = True

		cfg_ur = sharedConfig.getLanguageConfig("ur-pk")
		cfg_ur.synth = "googleTtsForNvda"
		cfg_ur.voice = "ur-pk"
		cfg_ur.enabled = True

		sharedConfig.languages["en"] = cfg_en
		sharedConfig.languages["ur-pk"] = cfg_ur
		sharedConfig.languages["ur"] = cfg_ur

		mixedText = "Auto TTS for NVDA \u0627\u06cc\u06a9 \u0627\u06cc\u0688 \u0622\u0646 \u06c1\u06d2"
		synth.speak([mixedText])

		# Chunk 1 (English) should be sent to eloquence
		self.assertEqual(len(eloquence.spoken), 1)
		self.assertEqual(len(google.spoken), 0)
		self.assertEqual(synth._activeLanguage, "en")
		self.assertEqual(synth._synth, eloquence)

		# When eloquence completes chunk 1, chunk 2 (Urdu) must switch to Google TTS
		synth._onSynthDoneSpeaking(eloquence)
		self.assertEqual(len(eloquence.spoken), 1)
		self.assertEqual(len(google.spoken), 1)
		self.assertEqual(synth._activeLanguage, "ur")
		self.assertEqual(synth._synth, google)

		# When google finishes chunk 2, speech finishes cleanly
		synth._onSynthDoneSpeaking(google)
		self.assertFalse(synth._isSpeaking)
		self.assertEqual(synth.speechQueue.qsize(), 0)

	def test_prewarming_does_not_corrupt_subsequent_chunk_synth_lookup(self):
		synth = self.makeDriver()
		synth._voice = "en"
		eloquence = self.FakeChild()
		eloquence.name = "eloquence"
		google = self.FakeChild()
		google.name = "googleTtsForNvda"

		synth._synthCache["eloquence"] = (eloquence, {})
		synth._synthCache["googleTtsForNvda"] = (google, {})
		synth._getSynthByName = lambda name: eloquence if name == "eloquence" else google

		cfg_en = sharedConfig.getLanguageConfig("en")
		cfg_en.synth = "eloquence"
		cfg_en.voice = ""
		cfg_en.enabled = True

		cfg_ur = sharedConfig.getLanguageConfig("ur-pk")
		cfg_ur.synth = "googleTtsForNvda"
		cfg_ur.voice = "ur-pk"
		cfg_ur.enabled = True

		sharedConfig.languages["en"] = cfg_en
		sharedConfig.languages["ur-pk"] = cfg_ur
		sharedConfig.languages["ur"] = cfg_ur

		# Start chunk with eloquence
		synth._startChunk("en", ["English Text"])
		self.assertEqual(synth._synth, eloquence)
		self.assertEqual(synth._preparedLangs.get("eloquence"), "en")

		# Prewarm next synth for Urdu
		synth._getSynth("ur-pk")
		# Crucial check: active synth and active prepared language must NOT have changed!
		self.assertEqual(synth._synth, eloquence)
		self.assertEqual(synth._preparedLangs.get("eloquence"), "en")

		# Now start chunk for Urdu: must resolve to Google TTS, NOT Eloquence!
		synth._startChunk("ur-pk", ["\u0627\u0631\u062f\u0648 \u0645\u062a\u0646"])
		self.assertEqual(synth._synth, google)
		self.assertEqual(synth._preparedLangs.get("googleTtsForNvda"), "ur-pk")


if __name__ == "__main__":
	unittest.main()
