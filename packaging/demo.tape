Output dist/v3.5.0/anisguard-demo.gif
Set Shell "bash"
Set FontSize 14
Set Width 1100
Set Height 620
Set Theme "Catppuccin Mocha"

Type "python3 scripts/anisguard_doctor.py doctor --repo . | head -n 22"
Enter
Sleep 2s
Type "./gem-core eval-tier-circuit . 'fix parser bug and run tests'"
Enter
Sleep 2s
Type "python3 unified_learning.py status --repo . | head -n 24"
Enter
Sleep 2.5s
