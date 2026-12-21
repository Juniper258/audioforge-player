# Optional lyrics visualization

## Context
The desktop player already publishes 24 frequency bands. A second capture
would need extra audio routing and device handling on both platforms.

## Decision
Load the locally bundled MIT-licensed Butterchurn 2.6.7 on demand. Map the
bands to a synthetic waveform for a single built-in MilkDrop preset.
Release the WebGL context on pause, on hide and when leaving lyrics.

## Consequences
The waveform approximates the spectrum and cannot reproduce the original
stereo phase. A 384 × 216 canvas and a 12 fps ceiling limit rendering cost.
The existing cover background remains available without WebGL 2.

## Alternatives considered
A native projectM renderer would require separate graphics integration
on each platform. A hosted renderer would prevent offline use.
