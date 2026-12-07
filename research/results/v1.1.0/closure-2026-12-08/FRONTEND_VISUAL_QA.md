# Frontend visual QA — 2026-12-08

Chromium visited the local product and research flows at desktop and mobile viewport sizes. The retained 21 screenshots cover overview, new trip, trips, saved places, agent activity, settings, evaluation, research dashboard, memory, and demonstration pages.

The desktop overview presents the primary trip action, status cards, saved trips, and recorded runs without overlap. The mobile overview stacks the same cards and trip/run lists into a single column; key actions remain visible and usable. The research dashboard keeps its evidence labels visible, including `NOT_RUN`, `N/A`, and `SEALED`, so empty or incomplete research is not rendered as success. The strategy-comparison table overflows its card at the 1440px desktop capture and requires horizontal scrolling to see every column; the clipped right side is a usability issue to fix in a later UI pass.

The screenshots use fixture/simulated data. They do not validate live model output or travel-provider responses. No critical clipped control or blocking layout defect was observed in the inspected captures.
