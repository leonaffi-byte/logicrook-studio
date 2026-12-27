library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.timing_pkg.all;

entity tb_counter_vhdl is
end entity tb_counter_vhdl;

architecture sim of tb_counter_vhdl is
    signal clk   : std_logic := '0';
    signal rst   : std_logic := '1';
    signal q     : std_logic_vector(COUNTER_WIDTH - 1 downto 0);
    signal pulse : std_logic;
begin
    clk <= not clk after 10 ns;

    dut : entity work.counter_vhdl
        port map (
            clk   => clk,
            rst   => rst,
            q     => q,
            pulse => pulse
        );

    stim : process
        variable pulses : natural := 0;
    begin
        wait for 45 ns;
        rst <= '0';
        for i in 1 to 24 loop
            wait until rising_edge(clk);
            wait for 1 ns;
            if pulse = '1' then
                pulses := pulses + 1;
            end if;
        end loop;
        assert pulses = 4
            report "FAIL: expected 4 pulses"
            severity failure;
        report "PASS: 4 pulses counted";
        std.env.stop;
    end process;
end architecture sim;
