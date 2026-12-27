// Prints what arrives on the topic of ECU 1's count.
#include "names.hpp"

#include <cstdio>

int main(int argc, char *argv[])
{
	rclcpp::init(argc, argv);
	const auto node = std::make_shared<rclcpp::Node>("count_display", computer);
	const auto subscription = node->create_subscription<Count>(count_topic, qos(), [](const Count &count) {
		std::printf("%s: %u\n", count_topic, count.data);
		std::fflush(stdout);
	});
	rclcpp::spin(node);
	rclcpp::shutdown();
	return 0;
}
