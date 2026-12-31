#!/bin/bash
# Memory Compression Protocol
# Rotates old episodes from episodic_memory.md into archival_memory.md

EPISODIC_FILE=".agents/memory/episodic_memory.md"
ARCHIVAL_FILE=".agents/memory/archival_memory.md"
MAX_EPISODES=25
MAX_SIZE_KB=50

if [ ! -f "$EPISODIC_FILE" ] || [ ! -f "$ARCHIVAL_FILE" ]; then
    echo "Memory files not found."
    exit 0
fi

# Check file size in KB
FILE_SIZE=$(du -k "$EPISODIC_FILE" | cut -f1)

# Count episodes
EPISODE_COUNT=$(grep -c "^### Episode" "$EPISODIC_FILE")

if [ "$EPISODE_COUNT" -gt "$MAX_EPISODES" ] || [ "$FILE_SIZE" -gt "$MAX_SIZE_KB" ]; then
    echo "Compressing memory: Found $EPISODE_COUNT episodes, Size: ${FILE_SIZE}KB (Limits: $MAX_EPISODES eps, ${MAX_SIZE_KB}KB)."
    
    # Calculate how many to archive
    if [ "$EPISODE_COUNT" -gt "$MAX_EPISODES" ]; then
        ARCHIVE_COUNT=$((EPISODE_COUNT - MAX_EPISODES))
    else
        # If triggered by file size, archive half the episodes (minimum 1)
        ARCHIVE_COUNT=$((EPISODE_COUNT / 2))
        if [ "$ARCHIVE_COUNT" -lt 1 ]; then ARCHIVE_COUNT=1; fi
    fi
    
    # Get the line number of the (ARCHIVE_COUNT + 1)th episode
    # This is where we want to split the file
    SPLIT_LINE=$(grep -n "^### Episode" "$EPISODIC_FILE" | head -n $((ARCHIVE_COUNT + 1)) | tail -n 1 | cut -d: -f1)
    
    if [ -n "$SPLIT_LINE" ]; then
        # Extract the header and the episodes to archive
        HEADER=$(head -n 5 "$EPISODIC_FILE")
        
        # Archival portion: from line 6 to SPLIT_LINE - 1
        ARCHIVE_PORTION=$(sed -n "6,$((SPLIT_LINE - 1))p" "$EPISODIC_FILE")
        
        # Kept portion: from SPLIT_LINE to end
        KEPT_PORTION=$(tail -n +$SPLIT_LINE "$EPISODIC_FILE")
        
        # Append to archival
        echo -e "\n## Archived Episodes (Auto-Compressed)\n" >> "$ARCHIVAL_FILE"
        echo "$ARCHIVE_PORTION" >> "$ARCHIVAL_FILE"
        
        # Rewrite episodic memory
        echo "$HEADER" > "$EPISODIC_FILE"
        echo -e "\n$KEPT_PORTION" >> "$EPISODIC_FILE"
        
        echo "Successfully archived $ARCHIVE_COUNT episodes."
    fi
else
    echo "No compression needed ($EPISODE_COUNT episodes <= $MAX_EPISODES)."
fi
