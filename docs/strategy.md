# Khoji Strategy

Last updated: 2026-10-13

## Purpose

This document records strategic project context for future LLMs and human
contributors working on Khoji. It should preserve the product, business, and
community direction behind the technical work, not just implementation tasks.

Khoji is not only a Gurbani audio-alignment project. The long-term goal is to
create a platform that provides value to the Sangat listening to Kirtan or
Katha, while also creating a direct value and revenue path for Gurudwaras and
Raagis.

## Phase One Strategy

The first commercial phase should resemble a Patreon, OnlyFans, or creator
platform model: Khoji should help creators and institutions provide valuable
content and services to their community, then allow the community to support
them financially. The platform can take a small slice of donations or payments
and pass the rest to the Gurudwara, Raagi, or Katha performer.

The important strategic point is that the platform must provide value on both
sides:

- For Gurudwaras and performers, Khoji should make live programs easier and
  better.
- For Sangat, Khoji should make listening, following along, discovering, and
  supporting programs easier.

## YC-Style Idea Assessment

Current rough score: 7.3 / 10.

This score is not a permanent truth. It is a snapshot of the idea quality based
on a Y Combinator-style rubric: market size, founder/market fit, certainty of a
big problem, and important or non-obvious insight.

| Criterion | Score | Current read |
|---|---:|---|
| Market size | 6.5 | Sikh-only is meaningful but not obviously venture-scale by itself. The market becomes more interesting if Khoji becomes the default Sikh media, projection, listening, and donation layer, or if the same pattern later expands to other devotional communities. |
| Founder/market fit | 7.5 | The technical fit is strong because the project is already focused on the hard Gurbani alignment problem. The missing proof is institutional access: real relationships with Gurudwaras, Raagis, and program organizers who will pilot the system. |
| Certainty of big problem | 7.0 | The projector workflow pain is real and specific, but it is not yet proven that Gurudwaras feel enough urgency to pay for it. Volunteer-run workflows often tolerate friction longer than a startup expects. |
| Important/new insight | 8.0 | The strongest insight is not "Patreon for Kirtan." It is: use live projector automation as the utility that earns venue adoption, then turn those live sessions into aligned recordings, listening, discovery, and donations. |

Important YC-style interpretation:

- A startup idea is a hypothesis about why a company can grow quickly.
- The first proof should be user behavior, not a beautiful strategy document.
- The near-term goal should be 10-100 users or institutions who love the narrow
  product.
- Khoji should solve one problem well before scaling into the full platform.

Public YC reference points:

- YC's essential advice emphasizes launching, talking to users, doing things
  that do not scale, and finding 10-100 customers who love the product:
  <https://www.ycombinator.com/blog/ycs-essential-startup-advice/>
- YC's startup idea framing treats an idea as a growth hypothesis:
  <https://www.ycombinator.com/blog/startup-school-week-1-recap-kevin-hale-and-eric-migicovsky/>
- YC has repeatedly funded adjacent payment, creator-economy, community, and
  marketplace patterns:
  <https://www.ycombinator.com/companies/industry/payments>
  <https://www.ycombinator.com/companies/industry/community>
- Relevant pattern examples include YouArt's "Patreon for AI originals" and
  Whatnot's community-first marketplace expansion:
  <https://www.ycombinator.com/companies/youart>
  <https://www.ycombinator.com/companies/whatnot>

## Venue Operating Problem Statements

The first venue product should be grounded in the real live-production
environment inside Gurudwaras, not only in the idealized projector workflow.

- Many Gurudwaras route multiple camera feeds into production software that adds
  news-channel-like bulletins below and beside the video feed. The final feed
  often goes primarily to YouTube live channels. Khoji has to compete with this
  existing setup by simplifying it and adding value that the current production
  software does not provide.
- The AV stack can include several speakers, an audio mixer, multiple Windows
  and Mac computers, cameras, projectors, stream encoders, and YouTube
  distribution. The product should treat this as an overly convoluted stack for
  a basic job: route camera and projector video, route audio cleanly, and keep
  the Sangat oriented.
- Communicating the next program is strategically important to Gurudwara
  management because future-program awareness keeps people coming to later
  gatherings. Khoji should make upcoming-program promotion an integral part of
  the live venue and stream experience, not an afterthought.

## Initial Product Wedge

Many Gurudwaras already project Gurbani text during Kirtan or Katha. The
workflow is valuable, but it usually requires a person to manually find and
advance the right text.

Khoji's first major value-add should be a model that listens to live Kirtan or
Katha and automatically displays the relevant Gurbani text on a projector.

This creates immediate local value:

- The Gurudwara gets a practical tool for the existing projector workflow.
- The Raagi or Katha performer can help the Sangat follow along without needing
  a dedicated text operator.
- The Sangat in the hall can see the current Gurbani text at the right moment.
- The system creates a natural reason for a Gurudwara to run Khoji during live
  programming.

The first wedge should stay narrow:

```text
automatic Gurbani projector for live Kirtan
```

Katha can come later. Katha is harder because it mixes Gurbani quotation,
commentary, references, and free speech. Kirtan maps more directly to canonical
Gurbani text and is the better first product surface.

## Recording And Distribution Loop

If the app can listen to live Gurbani and show the right text on the projector,
it can also record that program and send the recording to Khoji servers, subject
to the appropriate permissions and product policy.

Those recordings can become the basis for a Sangat-facing listening service,
similar in spirit to radio, YouTube Music, or other music-streaming experiences.
Listeners could open the Khoji app and hear Kirtan or Katha from Gurudwaras and
performers they care about.

The same alignment feature can then be reused on the phone:

- While the recording plays, the app shows the relevant Gurbani text.
- The Sangat gets a better listening and learning experience than raw audio.
- Recordings from live Gurudwara programs become more discoverable and useful.

## Effortless Home Listening And Connected Platforms

The household experience should build on the familiar habit of switching on the
TV, opening PTC, and tuning into Kirtan from Harmandir Sahib. Khoji should make
it just as easy to bring a Gurudwara program into the home: switch on the TV or
sound system, choose a familiar source, and let it play throughout the day.

Dedicated Android TV and Apple TV apps should eventually make Khoji a natural
part of this routine. The experience should require very little interaction
after setup, with easy access to favorite sources, simple remote controls, and
reliable playback for long listening sessions. People should be able to keep
Kirtan or Katha playing through their home sound systems without repeatedly
finding a link or managing playback on a phone.

As participating institutions become available on Khoji, the Sangat should be
able to tune into their local Gurudwara or any of the Panj Takht in India at any
time of day when a program is available. Live programming and recordings should
support this daily listening habit, with a clear distinction between what is
live now and what is a replay.

The experience should grow across platforms:

- Start with effortless audio access at home, then add live video so viewers
  can see the program taking place and follow its Gurbani text on the TV.
- Make donations available directly from the TV experience, with a simple way
  to support the Gurudwara or performer whose program is playing and a clear
  donation destination.
- Build useful smart-speaker interfaces if those devices become a common way
  to listen daily, including voice access to favorite Gurudwaras and programs.
  Devices with screens should support video and donations where appropriate.
- Extend the same experience to future platforms where people spend time
  listening or watching. Each interface should suit the device, so tuning in
  feels natural whether the user has a remote, a touchscreen, or voice controls.

The business hypothesis is that easier household access can turn occasional
link-based listening into a daily relationship with a Gurudwara. The Sangat
gets a low-effort way to stay connected from home, while Gurudwaras can reach
listeners around the world and receive donations in the same experience. The
listening, viewing, and donation flows should reinforce each other, making it
easy to support a program while staying tuned in.

This is a longer-term distribution strategy. Reliable live projection remains
the first wedge; TV, smart-speaker, and future-platform apps should extend the
listening and support experience as the platform matures.

## Holistic Gurbani Search Experience

The long-term Sangat-facing app should also be a strong Gurbani search product,
not only a live-program or recording player. A search for a Shabad should make
Khoji feel more complete than today's text-only Gurbani apps by showing several
ways to consume the same Gurbani in one place.

The search result for a Shabad should include:

- The Shabad text itself, so the user can read it directly the way they would
  in a conventional Gurbani app.
- Kirtan recordings where that Shabad was sung, ranked by useful signals such
  as listens, views, recency, venue, Raagi, and recording quality.
- Katha recordings where a Kathavachak quoted or explained that Shabad, with a
  deep link to the exact timestamp where the Shabad appears.
- Context about the source Gurudwara, performer, program, and donation
  destination when rights and attribution metadata allow it.

This turns Gurbani search into a unified read, listen, and learn surface:

- Read the Gurbani text.
- Listen to how different Raagis and Sangat have sung it.
- Hear explanations from leading Kathavachaks at the precise relevant moment.

The strategic ambition is a Gurbani super app: one screen should connect the
canonical text, live and recorded Kirtan, Katha explanations, discovery, and
support for Gurudwaras and performers. This is not the first wedge. The first
wedge should still be reliable live projection. But the data model, alignment
work, and recording pipeline should be built so this richer search experience
becomes possible later without re-architecting the product.

## Donation And Platform Revenue Model

The Sangat-facing app should include the ability to donate to the Gurudwara, the
Raagi, or the Katha performer associated with a recording or live stream.

The platform model is:

```text
Sangat donation
-> small Khoji platform slice
-> remaining amount paid to Gurudwara, Raagi, or performer
```

This resembles platform ecosystems such as Patreon, OnlyFans, the Apple App
Store, Shopify, and other creator or commerce platforms where the platform
provides infrastructure, discovery, tooling, and payment rails, then keeps a
small take rate.

The take rate should be small enough that the product feels aligned with the
community and the creators it serves.

## Strategic Loop

The intended loop for phase one is:

1. Khoji provides real-time Gurbani projection for Gurudwaras.
2. Gurudwaras and performers use Khoji during live Kirtan and Katha.
3. The live display and stream can communicate the next program clearly.
4. The app captures high-quality recordings from those sessions.
5. Recordings become available to the Sangat in a mobile listening experience.
6. The app displays synchronized Gurbani text while people listen.
7. Listeners can donate to the Gurudwara or performer.
8. Khoji takes a small platform slice and sends the rest to the creator or
   institution.
9. More Gurudwaras and performers are incentivized to use the platform.

## Implications For Future Work

Future technical work should keep this strategy in mind:

- Real-time alignment matters because it powers both projector display and
  mobile synchronized text.
- Venue reliability matters because Gurudwaras need the system to work during
  live programs.
- Existing AV-stack simplification matters because the product must beat a
  practical incumbent setup of camera feeds, bulletin overlays, audio routing,
  projectors, computers, and YouTube live output.
- Upcoming-program communication should be a first-class product surface because
  management cares about bringing people back to future gatherings.
- Recording capture, upload, rights, attribution, and payout metadata are core
  product concerns, not side features.
- The app should eventually support both live local display and asynchronous
  listening.
- Household distribution should support Android TV, Apple TV, home sound
  systems, and eventually smart speakers and emerging platforms, with shared
  source, program, playback, and donation information across those interfaces.
- The data model should be able to connect a recording to its Gurudwara,
  performer, program type, Gurbani text positions, and donation destination.
- Search should eventually be built around canonical Gurbani positions, so a
  Shabad can resolve to its text, all aligned Kirtan renditions, and all Katha
  explanations that quote or discuss it.
- Media metadata should support useful search ranking signals such as views,
  listens, performer, venue, program date, recording quality, rights status, and
  exact timestamp ranges for each Gurbani reference.
- The product should serve the Sangat while staying aligned with Gurudwaras and
  performers.

## Key Gotchas

- There are multiple customer types: Gurudwara committees, Raagis, Katha
  performers, local Sangat, mobile listeners, and donors. The first product
  should not try to satisfy all of them at once.
- The reliability threshold for projection is high. A wrong line on a public
  projector is embarrassing. Khoji needs manual override, confidence gating,
  and `wait` or `uncertain` states.
- The live-stream incumbent may already feel "good enough" because it has
  cameras, lower-third-style bulletins, side panels, and YouTube output. Khoji
  needs a clear simplification and value story before asking a venue to replace
  or route around it.
- Donation take rate is culturally sensitive. The internal business analogy can
  be Patreon or creator platforms, but the external framing should probably be
  patronage, seva support, transparent payment infrastructure, or creator
  support for Gurudwaras and Raagis.
- Recording rights and consent are core product requirements, not legal cleanup
  later.
- Gurudwara sales may be slow because committees, trust, budgets, and local
  relationships matter.
- A consumer listening app should not be assumed to work just because recordings
  exist. The app needs a reason to beat YouTube links, SikhNet habits, WhatsApp
  sharing, and existing live streams.
- Revenue should not depend only on marketplace liquidity. Test simple
  Gurudwara SaaS, install, or support pricing before relying on donation take
  rate.

## Near-Term Validation Tests

The next strategic proof should be a small, human-in-the-loop pilot rather than
a fully automated platform.

Useful validation questions:

- Can three Gurudwaras be convinced to try Khoji during real programming?
- Will any Gurudwara pay even a small amount, such as $50-$200/month, for
  reliable projector automation?
- Does Khoji reduce the number of people, computers, or manual steps needed to
  run the current projector, camera, audio, and YouTube live workflow?
- Do management teams value built-in next-program announcements enough to treat
  them as part of the core product?
- What accuracy and latency are good enough during a real Diwan?
- Does the product need to run fully offline during the program?
- Who has authority to approve recording and publishing: the committee, the
  Raagi, the Katha speaker, or all of them?
- Do listeners donate more when a recording includes synchronized Gurbani text?
- Do users prefer a Shabad search result that combines text, popular Kirtan
  renditions, and timestamped Katha explanations over separate Gurbani, YouTube,
  SikhNet, or live-stream search habits?
- Is the first 90-day wedge projector automation, recording capture, or
  donations? Pick one and let the others support it.

## Open Strategic Questions

These are not blockers for the first technical phase, but they should be
resolved before building the full platform:

- Who controls publishing rights for each recording: Gurudwara, performer, or
  both?
- How should consent be collected before a live program is uploaded?
- How should donations be split when a recording belongs to both a Gurudwara and
  an individual performer?
- What platform take rate is small enough to be trusted while still funding
  infrastructure and development?
- Should recordings be live-streamed, published after review, or both?
- What moderation, takedown, and attribution workflows are needed?
- What quality threshold should a recording or Katha timestamp meet before it
  appears inside canonical Shabad search results?
