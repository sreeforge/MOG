import ieee.std._2030_5.ns.ActivePower;
import ieee.std._2030_5.ns.ReactivePower;
import ieee.std._2030_5.ns.PowerOfTenMultiplierType;
import jakarta.xml.bind.JAXBContext;
import jakarta.xml.bind.JAXBElement;
import java.io.StringReader;
import java.io.StringWriter;
import javax.xml.namespace.QName;
import javax.xml.transform.stream.StreamSource;

public class Power {
    private static <T> T roundTrip(JAXBContext context, Class<T> type, T value) throws Exception {
        var ns = new QName("urn:ieee:std:2030.5:ns", type.getSimpleName());
        var xml = new StringWriter();
        context.createMarshaller().marshal(new JAXBElement<>(ns, type, value), xml);
        var reader = new StreamSource(new StringReader(xml.toString()));
        var parsed = context.createUnmarshaller().unmarshal(reader, type);
        if (!parsed.getName().equals(ns)) throw new IllegalStateException("namespace");
        return parsed.getValue();
    }

    public static void main(String[] args) throws Exception {
        var context = JAXBContext.newInstance(ActivePower.class, ReactivePower.class);
        var kilo = new PowerOfTenMultiplierType();
        kilo.setValue((byte) 3);
        var p = new ActivePower();
        p.setMultiplier(kilo);
        p.setValue(Short.parseShort(args[0]));
        var q = new ReactivePower();
        q.setMultiplier(kilo);
        q.setValue(Short.parseShort(args[1]));
        var watts = roundTrip(context, ActivePower.class, p);
        var vars = roundTrip(context, ReactivePower.class, q);
        System.out.println((long) (watts.getValue() * Math.pow(10, watts.getMultiplier().getValue())));
        System.out.println((long) (vars.getValue() * Math.pow(10, vars.getMultiplier().getValue())));
    }
}
