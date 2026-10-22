import com.mmm.his.cer.foundation.model.GfcPoa;
import gov.agency.msdrg.model.v2.MsdrgOption;
import gov.agency.msdrg.model.v2.MsdrgRuntimeOption;
import gov.agency.msdrg.model.v2.MsdrgValue;
import gov.agency.msdrg.model.v2.RuntimeOptions;
import gov.agency.msdrg.model.v2.enumeration.MarkingLogicTieBreaker;
import gov.agency.msdrg.model.v2.enumeration.MsdrgAffectDrgOptionFlag;
import gov.agency.msdrg.model.v2.enumeration.MsdrgDischargeStatus;
import gov.agency.msdrg.model.v2.enumeration.MsdrgHospitalStatusOptionFlag;
import gov.agency.msdrg.model.v2.enumeration.MsdrgSex;
import gov.agency.msdrg.model.v2.transfer.MsdrgClaim;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInput;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInputDxCode;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInputPrCode;
import gov.agency.msdrg.model.v2.transfer.output.MsdrgOutputData;
import gov.agency.msdrg.v430.MsdrgComponent;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * Minimal batch adapter around the official CMS MS-DRG V43 Java API.
 *
 * Input and output are tab-delimited row-level files. They must stay in the
 * protected derived-data directory, not in the repository.
 */
public final class CmsGrouperBatch {
    private static final String[] OUTPUT_HEADER = {
        "hadm_id", "initial_drg", "final_drg", "drg_title", "final_mdc",
        "return_code", "severity", "medical_surgical", "pdx_recognized",
        "recognized_secondary_count", "total_secondary_count",
        "recognized_procedure_count", "total_procedure_count", "error",
        "unrecognized_secondary_dxes", "unrecognized_procedures"
    };

    private CmsGrouperBatch() {}

    public static void main(String[] args) throws Exception {
        if (args.length != 2) {
            throw new IllegalArgumentException("Usage: CmsGrouperBatch INPUT.tsv OUTPUT.tsv");
        }

        RuntimeOptions flags = new RuntimeOptions(
            MsdrgHospitalStatusOptionFlag.NON_EXEMPT,
            MsdrgAffectDrgOptionFlag.COMPUTE,
            MarkingLogicTieBreaker.CODE_ORDER
        );
        MsdrgRuntimeOption runtime = new MsdrgRuntimeOption();
        runtime.put(MsdrgOption.RUNTIME_OPTION_FLAGS, flags);
        MsdrgComponent grouper = new MsdrgComponent(runtime);

        long processed = 0;
        long failed = 0;
        try (
            BufferedReader reader = Files.newBufferedReader(Path.of(args[0]), StandardCharsets.UTF_8);
            BufferedWriter writer = Files.newBufferedWriter(Path.of(args[1]), StandardCharsets.UTF_8)
        ) {
            String header = reader.readLine();
            if (header == null || !header.equals(
                "hadm_id\tage\tsex\tdischarge_status\tprincipal_dx\tsecondary_dxes\tprocedures"
            )) {
                throw new IllegalArgumentException("Unexpected input header");
            }
            writer.write(String.join("\t", OUTPUT_HEADER));
            writer.newLine();

            String line;
            while ((line = reader.readLine()) != null) {
                String[] fields = line.split("\t", -1);
                if (fields.length != 7) {
                    throw new IllegalArgumentException("Input row has " + fields.length + " columns");
                }
                String hadmId = fields[0];
                try {
                    MsdrgOutputData output = group(fields, grouper);
                    writer.write(formatOutput(hadmId, output));
                } catch (Exception error) {
                    failed++;
                    writer.write(errorOutput(hadmId, error));
                }
                writer.newLine();
                processed++;
            }
        } finally {
            grouper.close();
        }
        System.err.println("CMS grouper completed: " + processed + " claims; " + failed + " adapter errors.");
    }

    private static MsdrgOutputData group(String[] fields, MsdrgComponent grouper) throws Exception {
        int age = Integer.parseInt(fields[1]);
        MsdrgSex sex = switch (fields[2].toUpperCase()) {
            case "F" -> MsdrgSex.FEMALE;
            case "M" -> MsdrgSex.MALE;
            default -> MsdrgSex.UNKNOWN;
        };
        MsdrgDischargeStatus discharge = fields[3].isBlank()
            ? MsdrgDischargeStatus.NONE
            : MsdrgDischargeStatus.from(Integer.parseInt(fields[3]));
        MsdrgInputDxCode principal = new MsdrgInputDxCode(fields[4], GfcPoa.Y);

        List<MsdrgInputDxCode> secondary = new ArrayList<>();
        for (String code : splitCodes(fields[5])) {
            secondary.add(new MsdrgInputDxCode(code, GfcPoa.Y));
        }
        List<MsdrgInputPrCode> procedures = new ArrayList<>();
        for (String code : splitCodes(fields[6])) {
            procedures.add(new MsdrgInputPrCode(code));
        }

        // MIMIC-IV has no admission-diagnosis field or POA flags. The principal
        // diagnosis is used as admission diagnosis, and all diagnoses are POA=Y.
        MsdrgInput input = MsdrgInput.builder()
            .withAgeInYears(age)
            .withAgeDaysAdmit(0)
            .withAgeDaysDischarge(0)
            .withSex(sex)
            .withDischargeStatus(discharge)
            .withAdmissionDiagnosisCode(principal)
            .withPrincipalDiagnosisCode(principal)
            .withSecondaryDiagnosisCodes(secondary)
            .withProcedureCodes(procedures)
            .build();
        MsdrgClaim claim = new MsdrgClaim(input);
        grouper.process(claim);
        return claim.getOutput().orElseThrow(() -> new IllegalStateException("No grouper output"));
    }

    private static List<String> splitCodes(String value) {
        List<String> codes = new ArrayList<>();
        if (!value.isBlank()) {
            for (String code : value.split(";")) {
                if (!code.isBlank()) {
                    codes.add(code);
                }
            }
        }
        return codes;
    }

    private static String formatOutput(String hadmId, MsdrgOutputData output) {
        int recognizedSecondary = (int) output.getSdxOutput().stream()
            .filter(item -> item.isDiagnosisRecognizedByGrouper()).count();
        int recognizedProcedures = (int) output.getProcOutput().stream()
            .filter(item -> item.isProcedureRecognizedByGrouper()).count();
        String unrecognizedSecondary = String.join(";", output.getSdxOutput().stream()
            .filter(item -> !item.isDiagnosisRecognizedByGrouper())
            .map(item -> item.getInputDxCode().getValue()).toList());
        String unrecognizedProcedures = String.join(";", output.getProcOutput().stream()
            .filter(item -> !item.isProcedureRecognizedByGrouper())
            .map(item -> item.getInputPrCode().getValue()).toList());
        String[] values = {
            hadmId,
            formatDrg(output.getInitialDrg()),
            formatDrg(output.getFinalDrg()),
            clean(output.getFinalDrg().getDescription()),
            String.valueOf(output.getFinalMdc().getValue()),
            output.getFinalGrc().name(),
            output.getFinalSeverity().name(),
            output.getFinalMedSugType().name(),
            String.valueOf(output.getPdxOutput().isDiagnosisRecognizedByGrouper()),
            String.valueOf(recognizedSecondary),
            String.valueOf(output.getSdxOutput().size()),
            String.valueOf(recognizedProcedures),
            String.valueOf(output.getProcOutput().size()),
            "",
            unrecognizedSecondary,
            unrecognizedProcedures
        };
        return String.join("\t", values);
    }

    private static String errorOutput(String hadmId, Exception error) {
        String[] values = {
            hadmId, "", "", "", "", "ADAPTER_ERROR", "", "", "", "", "", "", "",
            clean(error.getClass().getSimpleName() + ": " + error.getMessage()), "", ""
        };
        return String.join("\t", values);
    }

    private static String formatDrg(MsdrgValue<Integer> drg) {
        return String.format("%03d", drg.getValue());
    }

    private static String clean(String value) {
        if (value == null) {
            return "";
        }
        return value.replace('\t', ' ').replace('\n', ' ').replace('\r', ' ');
    }
}
