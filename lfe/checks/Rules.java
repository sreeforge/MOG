import java.util.List;
import org.lfenergy.compas.validation.model.SclFileType;
import org.lfenergy.compas.validation.model.TypedValidationInput;
import org.lfenergy.compas.validation.service.XPathValidationService;
import org.lfenergy.compas.validation.xpath.XPathRule;

public class Rules {
    public static void main(String[] args) {
        int kv = Integer.parseInt(args[0]);
        String xml = args[1];
        var service = new XPathValidationService();
        var rules = List.of(
            new XPathRule("/SCL/Substation", "count(VoltageLevel) = 1"),
            new XPathRule("/SCL/Substation/VoltageLevel",
                "Voltage/@unit = 'V' and Voltage/@multiplier = 'k' and number(Voltage) = " + kv)
        );
        if (!service.validateRules(rules).isEmpty()) {
            throw new IllegalStateException("invalid rules");
        }
        var valid = new TypedValidationInput(xml, rules, SclFileType.SCD);
        var changed = new TypedValidationInput(xml.replace("multiplier=\"k\"", "multiplier=\"m\""),
                                                rules, SclFileType.SCD);
        if (!service.validate(valid).isValid() || service.validate(changed).getErrors().size() != 1) {
            throw new IllegalStateException("voltage rule");
        }
        System.out.println(rules.size());
    }
}
