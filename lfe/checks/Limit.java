import energy.trolie.client.model.common.RatingUnits;
import energy.trolie.client.model.common.RatingValue;
import energy.trolie.client.model.operatingsnapshots.RealTimeLimit;
import tools.jackson.databind.json.JsonMapper;
import java.util.List;

public final class Limit {
    public static void main(String[] args) {
        int amps = Integer.parseInt(args[0]);
        var mapper = new JsonMapper();
        var original = RealTimeLimit.builder()
            .resourceId("synthetic-line")
            .continuousOperatingLimit(RatingValue.fromAmps(amps))
            .emergencyOperatingLimits(List.of())
            .build();
        byte[] data = mapper.writeValueAsBytes(original);
        var copy = mapper.readValue(data, RealTimeLimit.class);
        var value = copy.getContinuousOperatingLimit();
        if (!copy.equals(original) || value.getUnits() != RatingUnits.AMPS
                || value.getAMPS() != amps || value.getMVA() != null || value.getMWAndPF() != null) {
            throw new IllegalStateException("rating-unit");
        }
        System.out.println(mapper.writeValueAsString(copy));
    }
}
