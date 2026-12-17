// Analyze the one ELF definition bound to a byte range by the Source Lens backend.
//@category AnisGuard

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.HexFormat;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.framework.Application;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.InstructionIterator;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.mem.MemoryBlockSourceInfo;
import ghidra.program.model.symbol.SourceType;
import ghidra.program.model.symbol.Symbol;

public class AnisGuardSelectedElfFunction extends GhidraScript {
    private static final int MAX_INSTRUCTIONS = 512;
    private static final int MAX_LINE = 512;
    private static final int MAX_PSEUDOCODE = 32768;

    @Override
    public void run() throws Exception {
        String[] arguments = getScriptArgs();
        String symbol = new String(HexFormat.of().parseHex(arguments[0]), StandardCharsets.US_ASCII);
        long fileOffset = Long.parseLong(arguments[1]);
        long extent = Long.parseLong(arguments[2]);
        if (fileOffset < 0 || extent < 1 || extent > 65536) {
            throw new IllegalArgumentException("Invalid ELF byte range");
        }

        JsonObject result = new JsonObject();
        result.addProperty("symbol", symbol);
        result.addProperty("offset", fileOffset);
        result.addProperty("extent", extent);
        result.addProperty("sha256", currentProgram.getExecutableSHA256());
        result.addProperty("ghidra", Application.getApplicationVersion());
        Path javaHome = Path.of(System.getProperty("java.home")).toRealPath();
        if (!arguments[3].equals(currentProgram.getExecutableSHA256()) ||
                !javaHome.equals(Path.of(arguments[4]).toRealPath()) ||
                Runtime.version().feature() != 25) {
            result.addProperty("error", "engine_binding");
        } else {
            analyze(result, symbol, fileOffset, extent);
        }
        Files.writeString(Path.of(arguments[5]), result.toString(), StandardOpenOption.CREATE_NEW);
    }

    private void analyze(JsonObject result, String symbol, long fileOffset, long extent)
            throws Exception {
        Function function = resolveFunction(symbol, fileOffset, extent);
        if (function == null) {
            result.addProperty("error", "symbol_unmapped");
            return;
        }
        Address entry = function.getEntryPoint();
        AddressSet range = new AddressSet(entry, entry.addNoWrap(extent - 1));
        DisassembleCommand disassembly = new DisassembleCommand(entry, range, true);
        if (!disassembly.applyTo(currentProgram, monitor)) {
            result.addProperty("error", "disassembly_failed");
            return;
        }

        AddressSet decoded = new AddressSet();
        InstructionIterator instructions = currentProgram.getListing().getInstructions(range, true);
        JsonArray assembly = new JsonArray();
        int count = 0;
        boolean clipped = false;
        while (instructions.hasNext()) {
            monitor.checkCancelled();
            Instruction instruction = instructions.next();
            if (!range.contains(instruction.getMinAddress(), instruction.getMaxAddress())) {
                result.addProperty("error", "disassembly_failed");
                return;
            }
            decoded.addRange(instruction.getMinAddress(), instruction.getMaxAddress());
            if (count++ < MAX_INSTRUCTIONS) {
                String line = address(instruction.getAddress()) + "  " + instruction;
                clipped |= line.length() > MAX_LINE;
                assembly.add(prefix(line, MAX_LINE));
            }
        }
        if (!decoded.contains(entry)) {
            result.addProperty("error", "disassembly_failed");
            return;
        }

        function.setBody(decoded);
        result.addProperty("address", address(entry));
        result.addProperty("decoded_bytes", decoded.getNumAddresses());
        result.addProperty("is_thunk", function.isThunk());
        result.add("assembly", assembly);
        result.addProperty("assembly_total", count);
        result.addProperty("assembly_truncated", clipped || count > MAX_INSTRUCTIONS);
        addPseudocode(result, function);
    }

    private Function resolveFunction(String name, long fileOffset, long extent) throws Exception {
        Function selected = null;
        for (MemoryBlock block : currentProgram.getMemory().getBlocks()) {
            monitor.checkCancelled();
            if (!block.isExecute() || !block.isInitialized() || block.isMapped()) {
                continue;
            }
            for (MemoryBlockSourceInfo source : block.getSourceInfos()) {
                if (source.getFileBytes().isEmpty() ||
                        source.getFileBytes().get().getFileOffset() != 0 ||
                        !source.containsFileOffset(fileOffset + extent - 1)) {
                    continue;
                }
                Address address = source.locateAddressForFileOffset(fileOffset);
                if (address == null) {
                    continue;
                }
                Function function = currentProgram.getFunctionManager().getFunctionAt(address);
                if (function == null || function.isExternal() || !hasImportedSymbol(address, name)) {
                    continue;
                }
                if (selected != null && !selected.getEntryPoint().equals(address)) {
                    return null;
                }
                selected = function;
            }
        }
        return selected;
    }

    private boolean hasImportedSymbol(Address address, String name) {
        for (Symbol symbol : currentProgram.getSymbolTable().getSymbols(address)) {
            if (symbol.getSource() == SourceType.IMPORTED && symbol.getName().equals(name)) {
                return true;
            }
        }
        return false;
    }

    private void addPseudocode(JsonObject result, Function function) {
        DecompInterface decompiler = new DecompInterface();
        try {
            if (!decompiler.openProgram(currentProgram)) {
                return;
            }
            DecompileResults decompiled = decompiler.decompileFunction(function, 20, monitor);
            if (!decompiled.decompileCompleted() || decompiled.getDecompiledFunction() == null) {
                return;
            }
            String code = decompiled.getDecompiledFunction().getC();
            if (code != null && !code.isBlank()) {
                result.addProperty("pseudocode", prefix(code, MAX_PSEUDOCODE));
                result.addProperty("pseudocode_truncated", code.length() > MAX_PSEUDOCODE);
            }
        } finally {
            decompiler.dispose();
        }
    }

    private static String address(Address address) {
        return "0x" + Long.toUnsignedString(address.getOffset(), 16);
    }

    private static String prefix(String value, int maximum) {
        if (value.length() <= maximum) {
            return value;
        }
        int end = Character.isHighSurrogate(value.charAt(maximum - 1)) ? maximum - 1 : maximum;
        return value.substring(0, end);
    }
}
