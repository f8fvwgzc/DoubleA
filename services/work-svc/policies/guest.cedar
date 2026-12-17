// guest: read and comment only, whatever team or project rows exist for them.
@id("guest-read-only")
forbid (
  principal in DoubleA::Role::"guest",
  action in [
    DoubleA::Action::"create", DoubleA::Action::"work", DoubleA::Action::"manage", DoubleA::Action::"agentic"
  ],
  resource
);
