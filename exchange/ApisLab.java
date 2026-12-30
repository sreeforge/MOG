/* Finite read-only APIS integration test for a network-disabled Linux guest. */
import io.vertx.core.AsyncResult;
import io.vertx.core.Handler;
import io.vertx.core.Vertx;
import io.vertx.core.VertxOptions;
import io.vertx.core.eventbus.Message;
import io.vertx.core.json.JsonArray;
import io.vertx.core.json.JsonObject;
import jp.co.sony.csl.dcoes.apis.common.ServiceAddress;
import jp.co.sony.csl.dcoes.apis.common.util.vertx.VertxConfig;
import jp.co.sony.csl.dcoes.apis.main.app.PolicyKeeping;
import jp.co.sony.csl.dcoes.apis.main.app.gridmaster.DataCollection;
import jp.co.sony.csl.dcoes.apis.main.app.gridmaster.DataResponding;
import jp.co.sony.csl.dcoes.apis.tools.web.EmulatorEmulator;

import java.net.HttpURLConnection;
import java.net.NetworkInterface;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

public final class ApisLab {
    private static final int PORT = 43900;
    private final Vertx bus;
    private volatile JsonObject readings;

    private ApisLab(Vertx bus) {
        this.bus = bus;
    }

    private static <T> T await(Consumer<Handler<AsyncResult<T>>> start) throws Exception {
        CompletableFuture<T> result = new CompletableFuture<>();
        start.accept(ar -> {
            if (ar.succeeded()) result.complete(ar.result());
            else result.completeExceptionally(ar.cause());
        });
        return result.get(8, TimeUnit.SECONDS);
    }

    private <T> T request(String address) throws Exception {
        Message<T> response = await(h -> bus.eventBus().send(address, null, h));
        return response.body();
    }

    private static JsonObject getLog() throws Exception {
        URL url = new URL("http://127.0.0.1:" + PORT + "/get/log");
        HttpURLConnection c = (HttpURLConnection) url.openConnection(Proxy.NO_PROXY);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setConnectTimeout(3000);
        c.setReadTimeout(5000);
        try {
            if (c.getResponseCode() != 200 || !"application/json".equals(c.getContentType()))
                throw new IllegalStateException("unexpected APIS response");
            try (var input = c.getInputStream()) {
                byte[] bytes = input.readNBytes(16385);
                if (bytes.length > 16384) throw new IllegalStateException("oversized APIS response");
                return new JsonObject(new String(bytes, StandardCharsets.UTF_8));
            }
        } finally {
            c.disconnect();
        }
    }

    private JsonObject collect(JsonObject next) throws Exception {
        readings = next;
        JsonObject batch = request(ServiceAddress.GridMaster.urgentUnitDatas());
        JsonObject web = getLog();
        if (!next.equals(batch) || !batch.equals(web))
            throw new IllegalStateException("collector and web response disagree");
        return web;
    }

    private JsonObject run(JsonObject input) throws Exception {
        VertxConfig.config.setJsonObject(new JsonObject().put("programId", "mog-lab")
                .put("unitId", "A").put("communityId", "harbor").put("clusterId", "demo")
                .put("emulatorEmulator", new JsonObject().put("port", PORT)));
        PolicyKeeping.cache().setJsonObject(new JsonObject()
                .put("memberUnitIds", new JsonArray().add("A").add("B"))
                .put("gridMaster", new JsonObject().put("dataCollectionPeriodMsec", 60000L)
                        .put("dataCollectionTimeoutMsec", 1000L)));

        ApisLab.<String>await(h -> bus.deployVerticle(new DataResponding(), h));
        ApisLab.<String>await(h -> bus.deployVerticle(new EmulatorEmulator(), h));
        JsonArray members = request(ServiceAddress.GridMaster.unitIds());
        JsonObject output = new JsonObject().put("members", members).put("cold", getLog());

        // Only the two unit inputs are synthetic. APIS collects and serves the readings.
        readings = input;
        var units = bus.eventBus().localConsumer(ServiceAddress.Controller.unitDatas(), msg -> {
            String address = msg.headers().get("replyAddress");
            JsonObject current = readings;
            for (String id : current.fieldNames())
                bus.eventBus().send(address, current.getJsonObject(id).copy());
        });
        ApisLab.<Void>await(units::completionHandler);
        ApisLab.<String>await(h -> bus.deployVerticle(new DataCollection(), h));
        // Wait for the collector's startup poll before changing the synthetic inputs.
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!input.equals(request(ServiceAddress.GridMaster.unitDatas()))) {
            if (System.nanoTime() > deadline) throw new IllegalStateException("startup collection");
            Thread.sleep(20);
        }
        output.put("complete", getLog());

        // Simulate an unavailable reading on the single event loop. The web
        // service still has its own independent copy of the previous inventory.
        CompletableFuture<Void> cleared = new CompletableFuture<>();
        bus.runOnContext(ignored -> {
            DataCollection.cache.setJsonObject(null);
            cleared.complete(null);
        });
        cleared.get(3, TimeUnit.SECONDS);
        if (request(ServiceAddress.GridMaster.unitDatas()) != null)
            throw new IllegalStateException("expected an empty collector");
        output.put("replayed", getLog());

        JsonObject missing = input.copy();
        missing.remove("B");
        output.put("partial", collect(missing));
        JsonObject incomplete = input.copy();
        incomplete.getJsonObject("B").getJsonObject("apis").remove("remaining_capacity_wh");
        output.put("incomplete", collect(incomplete));
        JsonObject changed = input.copy();
        changed.getJsonObject("B").getJsonObject("apis").put("remaining_capacity_wh", 500);
        changed.getJsonObject("B").getJsonObject("battery").put("rsoc", 50);
        return output.put("recovered", collect(changed));
    }

    public static void main(String[] args) throws Exception {
        var interfaces = Collections.list(NetworkInterface.getNetworkInterfaces());
        if (interfaces.size() != 1 || !interfaces.get(0).isLoopback())
            throw new IllegalStateException("requires isolated loopback");
        JsonObject input = new JsonObject(new String(System.in.readAllBytes(), StandardCharsets.UTF_8));
        Vertx bus = Vertx.vertx(new VertxOptions().setEventLoopPoolSize(1).setWorkerPoolSize(2));
        JsonObject result;
        try {
            result = new ApisLab(bus).run(input);
        } finally {
            ApisLab.<Void>await(bus::close);
        }
        System.out.println(result.put("java", Runtime.version().toString()).encode());
    }
}
