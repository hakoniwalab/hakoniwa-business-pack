// Reads the count of ECU 1 from the CAN bus and publishes it. It never sends on the bus.
#include "names.hpp"

#include <cerrno>
#include <cstdio>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <net/if.h>
#include <poll.h>
#include <sys/socket.h>
#include <system_error>
#include <unistd.h>

static int check(int result, const char *what)
{
	if (result < 0) {
		throw std::system_error(errno, std::generic_category(), what);
	}
	return result;
}

static int open_can(const char *interface)
{
	const int bus = check(socket(PF_CAN, SOCK_RAW | SOCK_CLOEXEC, CAN_RAW), "socket");
	const can_filter only{count_id, CAN_SFF_MASK | CAN_EFF_FLAG | CAN_RTR_FLAG};
	check(setsockopt(bus, SOL_CAN_RAW, CAN_RAW_FILTER, &only, sizeof(only)), "CAN_RAW_FILTER");
	sockaddr_can address{};
	address.can_family = AF_CAN;
	address.can_ifindex = static_cast<int>(if_nametoindex(interface));
	check(address.can_ifindex ? 0 : -1, interface);
	check(bind(bus, reinterpret_cast<sockaddr *>(&address), sizeof(address)), "bind");
	return bus;
}

int main(int argc, char *argv[])
{
	rclcpp::init(argc, argv);
	int status = 0;
	try {
		const auto node = std::make_shared<rclcpp::Node>("can_receiver", computer);
		const auto publisher = node->create_publisher<Count>(count_topic, qos());
		while (rclcpp::ok() && publisher->get_subscription_count() == 0) {
			rclcpp::sleep_for(std::chrono::milliseconds(50));
		}
		const int bus = open_can("can0");
		while (rclcpp::ok()) {
			pollfd ready{bus, POLLIN, 0};
			if (poll(&ready, 1, 100) > 0) {
				can_frame frame{};
				check(static_cast<int>(read(bus, &frame, sizeof(frame))), "read");
				if (frame.len == 4) {
					Count count;
					count.data = frame.data[0] | frame.data[1] << 8 | frame.data[2] << 16 | static_cast<uint32_t>(frame.data[3]) << 24;
					std::printf("CAN 0x%03X from ECU 1: %u\n", count_id, count.data);
					std::fflush(stdout);
					publisher->publish(count);
				}
			}
			rclcpp::spin_some(node);
		}
		close(bus);
	} catch (const std::exception &error) {
		std::fprintf(stderr, "can_receiver: %s\n", error.what());
		status = 1;
	}
	rclcpp::shutdown();
	return status;
}
