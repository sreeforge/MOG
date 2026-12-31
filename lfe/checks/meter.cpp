#include <ocpp/v2/messages/MeterValues.hpp>
#include <iostream>

int main() {
    nlohmann::json raw;
    std::cin >> raw;
    auto request = raw.get<ocpp::v2::MeterValuesRequest>();
    nlohmann::json wire = request;
    raw.erase("evseId");
    try {
        raw.get<ocpp::v2::MeterValuesRequest>();
        return 2;
    } catch (const nlohmann::json::out_of_range&) {
        std::cout << nlohmann::json{{"message", request.get_type()}, {"request", wire}};
    }
    return 0;
}
