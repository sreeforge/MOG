import eu.knowledge.engine.smartconnector.api.Binding;
import eu.knowledge.engine.smartconnector.api.BindingSet;
import eu.knowledge.engine.smartconnector.api.BindingValidator;
import eu.knowledge.engine.smartconnector.api.GraphPattern;
import org.apache.jena.query.QueryExecutionFactory;
import org.apache.jena.rdf.model.ModelFactory;
import java.util.Set;

public class Query {
    public static void main(String[] args) {
        var model = ModelFactory.createDefaultModel();
        model.createResource("urn:mog:site").addLiteral(model.createProperty("urn:mog:energy"),
                Integer.parseInt(args[0]));
        var pattern = new GraphPattern("?site <urn:mog:energy> ?kwh .");
        var validator = new BindingValidator();
        var sparql = "SELECT ?site ?kwh WHERE { " + pattern.getPattern() + " }";
        try (var execution = QueryExecutionFactory.create(sparql, model)) {
            var rows = execution.execSelect();
            var row = rows.next();
            var binding = new Binding(row);
            var subset = binding.keepOnly(Set.of("site"));
            var incoming = new BindingSet();
            incoming.add(subset);
            var answers = new BindingSet();
            answers.add(binding);
            validator.validatePartialBindings(pattern, incoming);
            validator.validateCompleteBindings(pattern, answers);
            validator.validateIncomingOutgoingAnswer(pattern, incoming, answers);
            try {
                validator.validateCompleteBindings(pattern, incoming);
                throw new IllegalStateException("partial answer accepted");
            } catch (IllegalArgumentException expected) {
                // An incoming site filter is insufficient for an answer with both variables.
            }
            if (rows.hasNext() || binding.size() != 2 || subset.size() != 1 ||
                !subset.isSubBindingOf(binding) || binding.isSubBindingOf(subset) ||
                !subset.get("site").equals("<urn:mog:site>")) {
                throw new IllegalStateException("binding mismatch");
            }
            try {
                subset.put("?notAllowed", "0");
                throw new IllegalStateException("variable name");
            } catch (IllegalArgumentException expected) {
                System.out.println(row.getLiteral("kwh").getInt());
            }
        }
    }
}
