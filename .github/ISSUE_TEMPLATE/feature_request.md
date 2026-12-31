---
name: Feature request
about: Propose a capability improvement aligned with AnisGuard's local-first contract
title: "[Feature]: "
labels: ["enhancement"]
assignees: []
---

## Problem & Motivation
Explain **why** this capability is needed and what failure mode or friction it solves.

## Proposed Scope & Boundaries
- Affected subsystem(s): (`gem-core` C++17 / Adaptive LOD & hooks / Memory lifecycle / UI / Windows parity)
- Preservation & reversibility impact: (preview, SHA-256 receipts, drift refusal, undo)
- Read-only / Observer Mode invariant: (confirm zero disk/learning writes when `ANISGUARD_OBSERVER_MODE=1`)

## Alternatives & Non-Goals
What simpler alternatives were considered, and what stays explicitly out of scope?

## Acceptance Criteria
- How should this be verified across Linux (`server.py`, `gem-core`) and Windows (`server.ps1`, `gem-core.exe`)?
