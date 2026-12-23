# iPhone Audio and Implicit Line-Label Collection

Researched: 2026-10-08. Scope: official Apple, Expo, and React Native sources;
documentation research only, not device validation. Expo React Native is the
user-provided planning baseline; no dependency version was selected or installed.
Model selection, training/data strategy, cloud services, and pricing are out of scope.

## Product Boundary

**User requirements:** A person explicitly starts a microphone session while
following external live kirtan or playback from YouTube/YouTube Music through
the same iPhone's speaker. The topmost viewed canonical Gurmukhi line is
pinned as the current candidate; scroll/settle events provide implicit labels,
with minimal manual correction. Background and screen-lock continuation are
desired, not an actual 24/7 service. Recognition content stays Gurmukhi-only;
optional internal-file playback is a distinct collection mode.

**Conclusion:** The documented APIs support this direction, but do not establish
uninterrupted recording, exact label timing, or label correctness. Background
recording is supported with the audio background capability; calls and other
sessions can interrupt it. Force-quit terminates the app and normally prevents
background relaunch. Do not promise survival of force-quit, system termination,
crash, or reboot. [Apple recording category](https://developer.apple.com/documentation/avfaudio/avaudiosession/category-swift.struct/record),
[Apple DTS background limits](https://developer.apple.com/forums/thread/685525).

## Documented Platform Facts

| Area | Evidence and constraint |
| --- | --- |
| Session configuration | `AVAudioSession` declares audio behavior; its default configuration does not permit recording. `AVAudioRecorder` records the active input to a file and supports pause/resume. Recording requires a recording-capable category. [Audio session](https://developer.apple.com/documentation/avfaudio/avaudiosession), [Recorder](https://developer.apple.com/documentation/avfaudio/avaudiorecorder). |
| Permission and consent | `AVAudioApplication.requestRecordPermission` requests microphone access. `NSMicrophoneUsageDescription` is required; missing it can terminate the app. Without permission, input is silence. App Review 2.5.14 requires explicit consent and a clear recording indication, including for logged user activity. [Permission API](https://developer.apple.com/documentation/avfaudio/avaudioapplication/requestrecordpermission(completionhandler:)), [Review guidelines](https://developer.apple.com/app-store/review/guidelines/uk/#software-requirements). |
| Background and lock | Apple's recording category documents `UIBackgroundModes: audio` for continuation when backgrounded or locked. This does not suppress calls, alarms, or nonmixable-session interruptions. [Recording category](https://developer.apple.com/documentation/avfaudio/avaudiosession/category-swift.struct/record). |
| Interruptions | Observe session interruption/deactivation and resumption signals, rather than assuming recording continues. Apple's current article distinguishes iOS 26-and-earlier interruption notifications from iOS 27+ lifecycle notifications; availability must match the deployment target. A resumption recommendation is not evidence that audio was actually captured again. [Handling interruptions](https://developer.apple.com/documentation/avfaudio/handling-audio-interruptions). |
| Routes and formats | Headphone, Bluetooth, and USB changes produce route notifications. An engine I/O sample-rate or channel-count change stops and uninitializes the engine; existing connections may need new formats. [Route changes](https://developer.apple.com/documentation/avfaudio/responding-to-audio-route-changes), [Engine configuration change](https://developer.apple.com/documentation/avfaudio/avaudioengineconfigurationchangenotification). |

**Product policy, not a universal API claim:** Request permission and activate
recording only after an explicit foreground Start action; expose recording,
interrupted, and stopped states. Consent should cover both microphone audio and
viewing-event collection. Background continuation is not permission for an
invisible fresh session. Reactivation can fail, including when another session
has priority or a background nonmixable session cannot interrupt others.
[Apple session error codes](https://developer.apple.com/documentation/coreaudiotypes/avaudiosession/errorcode/insufficientpriority).

## Expo Scope and Build Boundary

The current `expo-audio` docs show `enableBackgroundRecording: true` adding iOS's
audio background mode, plus runtime `allowsRecording` and
`allowsBackgroundRecording`. Recordings default to purgeable cache;
`directory: 'document'` selects persistent storage. Recorder state includes
`durationMillis`, `isRecording`, and reset/error signals; media-services reset
requires re-preparation. Status polling defaults to 500 ms. No microphone
sample-to-host-clock mapping is documented; `AudioSample` concerns player
sampling. Headphone/Bluetooth disconnection is documented to stop audio.
[Expo audio](https://docs.expo.dev/versions/latest/sdk/audio/).

Expo Go includes this library, but cannot establish that Khoji's own native
configuration or custom timing code works. A development build permits custom
native libraries/configuration; changes require rebuilding. Swift functionality
can be exposed through Expo Modules. **Engineering inference:** retain Expo/RN
for the reader; validate background behavior in an actual development build.
Add a native timing/recording module only if the required clock accuracy,
event visibility, or segment continuity exceeds the documented JS API.
[Development builds](https://docs.expo.dev/develop/development-builds/introduction/),
[Expo Modules](https://docs.expo.dev/modules/overview/).

## Timing and Label Semantics

**Facts:** `AVAudioRecorder.currentTime` is recording-relative seconds and returns
zero after stop; `deviceCurrentTime` is the host audio-device time used for
scheduling. `AVAudioEngine` manages audio nodes; a node tap supplies audio buffers
and capture time. `AVAudioTime` can pair sample position/rate with monotonic host
time (`mach_absolute_time`); validity flags matter.
[Recorder time](https://developer.apple.com/documentation/avfaudio/avaudiorecorder/currenttime),
[Device time](https://developer.apple.com/documentation/avfaudio/avaudiorecorder/devicecurrenttime),
[Engine](https://developer.apple.com/documentation/avfaudio/avaudioengine),
[Tap callback](https://developer.apple.com/documentation/avfaudio/avaudionodetapblock),
[Audio time](https://developer.apple.com/documentation/avfaudio/avaudiotime).

React Native emits `onScroll` at most once per frame. Drag-end can be followed by
momentum; momentum-end signals that gliding stopped. These are UI events, not
documented sample-clock synchronization points.
[ScrollView events](https://reactnative.dev/docs/scrollview#onscroll).

**Engineering proposals, requiring measurement:**

- Treat `Date.now()` at a JS callback as receipt wallclock, not audio capture
  time. Keep wallclock for provenance; map events to native monotonic host time
  and segment-local sample positions using measured clock anchors. Native
  receipt time alone still includes event-delivery delay. Preserve timing
  uncertainty and start new anchors after discontinuities; never interpolate
  through missing audio.
- Define the pinned candidate from actual line layout and the reader's top
  boundary. Record candidate changes plus settled events, handling both
  no-momentum drag-end and momentum-end. Save initial selection, stable
  shabad/line IDs, corpus version, and event origin; preserve raw events before
  deriving intervals. Do not count programmatic scrolling as user confirmation.
- A settled line is a weak hint, not a precise sung boundary. Reading ahead,
  lag, repeats, skipped lines, and instrumental passages remain ambiguous.
  Retain an inexpensive undo/change-line/unknown correction path, using
  Gurmukhi-facing controls. A repeated unchanged line is not a new confirmed
  occurrence merely because time passed.
- Background/lock can preserve audio but produces no new viewed-line evidence.
  Mark label observation inactive; do not silently extend the last line across
  the entire locked interval. Reconfirm the candidate when viewing resumes.

## Durable Segments

**Facts:** `AVAudioRecorder.stop()` closes its file. `AVAudioFile.close()` gives
control over when a written file's header is updated. Neither documentation
establishes crash-safe finalization of an in-progress file or gapless
stop/start rotation.
[Recorder stop](https://developer.apple.com/documentation/avfaudio/avaudiorecorder/stop()),
[Audio-file close](https://developer.apple.com/documentation/avfaudio/avaudiofile/close()).

**Proposal:** Bound potential loss with periodically finalized durable segments
and a separately persisted event/segment manifest. Record actual frame count,
format, clock anchors, sequence, and completion/error state. Recover finalized
segments on next launch; flag an unfinished tail rather than inventing success.
No fixed segment length or format is established by this research. Measure
rotation gaps; if uninterrupted segmentation is required, assess native buffer
capture with a separate file writer. Do not treat a JS timer as proof of reliable
locked-screen rotation. Test new-file creation under device lock, storage
exhaustion, and unexpected termination explicitly.

## Microphone Versus Internal Playback

**Facts:** `playAndRecord` supports simultaneous input/output and is nonmixable
by default; mixing is configurable. It does not turn the microphone recorder
into a system-audio loopback: the recorder captures the active input. ReplayKit
documents app/microphone capture and incompatibility with `AVPlayer` content,
not an unrestricted arbitrary-other-app YouTube audio feed.
[Duplex category](https://developer.apple.com/documentation/avfaudio/avaudiosession/category-swift.struct/playandrecord),
[Recorder input](https://developer.apple.com/documentation/avfaudio/avaudiorecorder),
[ReplayKit](https://developer.apple.com/documentation/replaykit).

**Engineering implications:** External live kirtan uses microphone capture.
Optional internal-file labeling should reference the source file's playback
position, including pauses/seeks/rate changes, rather than re-recording its
speaker output. If mic and playback run together, speaker leakage contaminates
capture; monitoring the mic through speakers can create feedback. Prefer no
mic monitoring and test headphone routing. Acoustic pickup of another app's
speaker output is not direct digital capture and is not a reliable YouTube
ingestion design. Do not assume voice-oriented processing preserves music.

**User-confirmed same-phone use case:** Test `playAndRecord` with
`mixWithOthers` for acoustic pickup while YouTube or YouTube Music plays. This
is a feasibility hypothesis, not demonstrated compatibility: inspect the actual
input/output routes and intelligible captured vocals. Headphones are not a
substitute for the requested speaker-to-mic path. Switching to Khoji also
requires the source app to permit continued playback for that account/content;
Google documents background-play membership/settings requirements. Test both
apps separately on the user's iPhone, including switching apps and locking.
Do not infer source playback timestamps from mic time, and do not claim digital
loopback access. Fall back to external playback or optional original-file
labeling if this mode cannot be made reliable.
[Apple mixing](https://developer.apple.com/documentation/avfaudio/avaudiosession/categoryoptions-swift.struct/mixwithothers),
[YouTube background playback](https://support.google.com/youtube/answer/6308116?hl=en),
[YouTube Music background playback](https://support.google.com/youtubemusic/answer/6313552?hl=en).

## Evidence Still Needed

Before making reliability or accuracy claims, test a physical iPhone development
build: long foreground/background/locked sessions; permission denial; accepted
and declined calls; Bluetooth/USB connect/disconnect; media-services reset;
segment rotation while locked; low storage; force-quit and relaunch recovery.
Compare decoded audio continuity and frame counts with the manifest. Use an
independent audible/visible timing reference to measure event-to-audio error
under rapid scrolling and JS load. Separately review whether settled candidates
match the sung Gurmukhi line. Choose acceptance thresholds before that test;
none are established here. No recorder, bridge, or device test was implemented
as part of this memo.
