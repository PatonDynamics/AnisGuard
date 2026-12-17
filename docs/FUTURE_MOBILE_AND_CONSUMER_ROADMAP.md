# ANISGUARD: FUTURE MOBILE & CONSUMER ROADMAP
### Architecture Strategy for Consumer Packaging, Mobile Vaults, and Cross-Liaison Verification
*Documented on 16 November 2026 based on owner and partner product direction.*

---

## 1. Desktop Packaging: Tauri vs. Portable Go/C++

When packaging AnisGuard for everyday users (the "Offline Portability Test"), the app must be a **zero-install, standalone application** that requires no terminal, no Python installation, and no complex configuration.

### The Stargate Connection: Why "Tauri"?
In the *Stargate* universe, the *Tau'ri* are the humans of Earth—resourceful, adaptable, taking advanced alien technologies and building practical, reliable engineering around them. In modern software, **Tauri** is a framework that reflects that exact philosophy: it takes web frontend technologies and wraps them in a hyper-optimized, low-overhead native shell.

### Technical Comparison: Tauri vs. Portable Go/C++

| Feature | Tauri (Rust + Native OS Webview) | Portable Standalone C++ / Go | Electron (Slack / VS Code) |
| :--- | :--- | :--- | :--- |
| **Binary Size** | **~10 – 15 MB** | **~2 – 5 MB** | 150 – 250 MB (Bloated) |
| **RAM Consumption** | **~30 – 50 MB** | **~10 – 20 MB** | 300 – 800 MB |
| **UI Flexibility** | **Unlimited** (Reuses existing `ui/` HTML/CSS/JS) | **Rigid** (Requires ImGui, Qt, or native Win32) | Unlimited |
| **C++ Core Integration**| **Zero Overhead** (Rust FFI calls `gem-core` directly) | **Direct** (Native C++ compilation) | Slow Node-API bridges |
| **Cross-Platform Support**| **Windows, Linux, macOS, iOS, Android** | Separate GUI code per OS | Windows, Linux, macOS |

### The Verdict: Why Tauri is the Golden Path for AnisGuard
1. **Existing UI Reuse:** We do not have to throw away our modular glass UI (`ui/index.html`, `ui/app.js`). Tauri renders it using the browser engine already built into the operating system (WebView2 on Windows, WebKit on Mac/iOS, WebKitGTK on Linux).
2. **Native C++ Linkage:** Tauri’s Rust backend connects to our high-performance `gem-core.cpp` engine through standard C-bindings with zero performance penalty.
3. **Zero-Install Single File:** It compiles to a single `.exe` or `.app` that can be placed on a USB drive and double-clicked.

---

## 2. The Mobile Vision: AnisGuard for iOS & Android
*(Addressing the Partner's Questions: Daily Use, ChatGPT, Gemini, and Google Searches)*

The goal is to bring AnisGuard’s permanent memory and safety shields to a smartphone, where non-coders predominantly interact with AI.

```mermaid
flowchart TD
    User["User on Phone"] --> Input["User Query / Search"]
    Input --> Vault["AnisGuard Mobile Vault (Local C++ gem-core)"]
    
    subgraph OnDevice["On-Device Private Realm (0 MB Sent to Cloud)"]
        Vault --> LocalMem["Local 3-Tier Memory & Daily Notes"]
        Vault --> Shields["Privacy & Hallucination Shields"]
    end
    
    Vault --> Augment["Augmented & Sanitized Query"]
    
    subgraph CloudAI["Target AI Providers"]
        Augment --> GPT["ChatGPT App (OpenAI)"]
        Augment --> Gem["Gemini App (Google)"]
        Augment --> GSearch["Google Search"]
    end
```

### Key Questions Answered:

#### Q1: Does it run always on the phone? Does it drain the battery?
* **How it runs:** AnisGuard runs as an ultra-lightweight background daemon or on-demand service.
* **Battery impact:** Because `gem-core` is written in native C++17 rather than a bloated runtime, indexing a document takes 16 milliseconds and uses less than 5 MB of RAM. It stays completely dormant until the user invokes it, causing **zero background battery drain**.

#### Q2: How can it connect to proprietary apps like ChatGPT and Gemini on a phone?
Smartphones sandbox apps strictly. However, AnisGuard can bridge with commercial AI apps using three non-invasive architectures:
1. **Local Loopback Proxy (`127.0.0.1:8080`):** For custom or open mobile clients, AnisGuard acts as the local gateway, injecting long-term memory into prompts before forwarding them to OpenAI/Google APIs.
2. **Mobile Share Sheet / Keyboard Extension:** When typing in ChatGPT or Gemini, the user taps the AnisGuard icon on their keyboard or shares a document to AnisGuard. AnisGuard instantly searches the on-device vault and pastes the exact, verified memory into the chat.
3. **Accessibility Service Overlay (Android):** AnisGuard can detect when ChatGPT or Gemini is active and surface a floating "Memory Pill" offering relevant past notes.

#### Q3: Can it integrate with general Google Searches?
* **The "Personal Search Companion":** When she searches Google for a recipe, medical symptom, home repair, or study topic, AnisGuard runs a simultaneous local query against her private memory vault.
* **The Result:** Directly alongside Google's web results, AnisGuard displays a discrete private banner:
  > *"You researched this topic 3 weeks ago in Document X. You decided on Option B."*
* Google never sees her private notes; the matching happens entirely on the phone.

---

## 3. Non-Coding Domain Presets

To make AnisGuard invaluable for everyday individuals, the 6 Protection Shields must expand into non-coding domains:

| Domain | User Need | AnisGuard Shield / Preset |
| :--- | :--- | :--- |
| **Research & Study** | Finding source material without hallucinations | **Source Attribution Guard:** Flags claims that don't match an actual paragraph in the indexed PDFs. |
| **Writing & Editing** | Consistent tone, characters, and plot memory | **Narrative Continuity Guard:** Flags contradictions across chapters (e.g. eye color change, timeline jumps). |
| **Legal & Compliance** | Confidentiality and accurate citations | **Privacy Exfiltration Guard:** Guarantees zero client names or SSNs ever leave the device. |
| **General Everyday** | Personal notes, recommendations, planning | **Context Recall Engine:** Connects past thoughts, lists, and conversations across apps. |

---

## 4. The Cross-Liaison Third-Party Checker Architecture

To combat model fatigue ("lost in the middle") and prevent overconfidence during extended work sessions, AnisGuard will formalize the **Cross-Liaison Adversarial Auditor**:

```mermaid
sequenceDiagram
    autonumber
    actor User as Human Operator
    participant Primary as Primary Agent (In-Conversation)
    participant Liaison as Liaison Station (Local Service)
    participant Auditor as Adversarial Auditor (Isolated Subagent)
    participant OS as Physical System & Compilers

    User->>Primary: Request complex feature / synthesis
    Primary->>OS: Generate code & draft tests
    Primary->>Liaison: Submit candidate for independent verification
    Note over Liaison,Auditor: Clean Context Window (Zero Fatigue)
    Liaison->>Auditor: Pass raw code + strict acceptance criteria
    Auditor->>OS: Execute isolated adversarial checks & compilers
    OS-->>Auditor: Return real exit codes & error traces
    alt Verification Succeeded
        Auditor-->>Liaison: APPROVED (Ground truth verified)
        Liaison-->>Primary: Proceed with merge
        Primary-->>User: Report verified completion with evidence
    else Hallucination or Flaw Detected
        Auditor-->>Liaison: REJECTED (Contradiction found)
        Liaison-->>Primary: Halt & force repair before user sees output
    end
```

### Core Rules of the Auditor:
1. **Isolated Context:** The Auditor starts with an empty turn history so it never suffers from the primary agent's cognitive fatigue.
2. **Ground Truth First:** The Auditor is instructed to assume the primary agent might be hallucinating and must verify all claims against actual compiler/test output.
3. **Zero Self-Grading:** The primary agent can never approve its own milestones.

---

## 5. Summary Milestone Tracking

* [x] **Task T716 Completed & Sealed:** All 454 CI tests passed, startup hooks verified, and cryptographic evidence sealed in `.codex/recovery/20261116T-t716-audit-repair-closure/bundle`.
* [ ] **Phase 8.1 (Consumer Desktop Prototype):** Tauri v2 scaffold with `gem-core` Rust FFI and drag-and-drop UI.
* [ ] **Phase 8.2 (Cross-Liaison Auditor):** Automated background subagent verification harness.
* [ ] **Phase 8.3 (Mobile Vault Concept):** ARM64 C++ compilation and on-device privacy proxy proof-of-concept.
