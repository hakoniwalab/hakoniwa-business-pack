// can_up <interface> <bit/s>: what `ip link set can0 up type can bitrate 500000` does. The small Linux has no such `ip`.
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <linux/can/netlink.h>
#include <linux/if_link.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <sys/socket.h>
#include <unistd.h>

struct Request {
	nlmsghdr header{};
	ifinfomsg interface{};
	char attributes[128]{};

	rtattr *add(unsigned short type, const void *data, size_t size)
	{
		auto *attribute = reinterpret_cast<rtattr *>(reinterpret_cast<char *>(this) + NLMSG_ALIGN(header.nlmsg_len));
		attribute->rta_type = type;
		attribute->rta_len = static_cast<unsigned short>(RTA_LENGTH(size));
		if (size > 0) {
			std::memcpy(RTA_DATA(attribute), data, size);
		}
		header.nlmsg_len = NLMSG_ALIGN(header.nlmsg_len) + RTA_ALIGN(attribute->rta_len);
		return attribute;
	}

	// The attributes added since then are inside this one.
	void close(rtattr *outer)
	{
		outer->rta_len = static_cast<unsigned short>(
			reinterpret_cast<char *>(this) + header.nlmsg_len - reinterpret_cast<char *>(outer));
	}
};

int main(int argc, char *argv[])
{
	const unsigned index = argc == 3 ? if_nametoindex(argv[1]) : 0;
	can_bittiming timing{};
	timing.bitrate = argc == 3 ? static_cast<__u32>(std::strtoul(argv[2], nullptr, 10)) : 0;
	if (index == 0 || timing.bitrate == 0) {
		std::fprintf(stderr, "usage: can_up <interface> <bit/s>\n");
		return 1;
	}

	Request request;
	request.header.nlmsg_len = NLMSG_LENGTH(sizeof(ifinfomsg));
	request.header.nlmsg_type = RTM_NEWLINK;
	request.header.nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
	request.interface.ifi_index = static_cast<int>(index);
	request.interface.ifi_flags = request.interface.ifi_change = IFF_UP;
	rtattr *info = request.add(IFLA_LINKINFO, nullptr, 0);
	request.add(IFLA_INFO_KIND, "can", 3);
	rtattr *data = request.add(IFLA_INFO_DATA, nullptr, 0);
	request.add(IFLA_CAN_BITTIMING, &timing, sizeof(timing));
	request.close(data);
	request.close(info);

	struct {
		nlmsghdr header;
		nlmsgerr error;
		char rest[512];
	} answer{};
	const int netlink = socket(AF_NETLINK, SOCK_RAW, NETLINK_ROUTE);
	if (netlink < 0 || send(netlink, &request, request.header.nlmsg_len, 0) < 0 || recv(netlink, &answer, sizeof(answer), 0) < 0) {
		std::perror("can_up");
		return 1;
	}
	close(netlink);
	if (answer.header.nlmsg_type != NLMSG_ERROR || answer.error.error != 0) {
		std::fprintf(stderr, "can_up: %s\n", std::strerror(-answer.error.error));
		return 1;
	}
	return 0;
}
