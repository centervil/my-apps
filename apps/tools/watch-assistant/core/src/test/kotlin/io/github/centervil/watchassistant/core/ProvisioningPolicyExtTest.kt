package io.github.centervil.watchassistant.core

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ProvisioningPolicyExtTest {
    @Test
    fun testCanProvisionConditions() {
        assertTrue(ProvisioningPolicyExt.canProvision(false, false))
        assertTrue(ProvisioningPolicyExt.canProvision(true, false))
        assertTrue(ProvisioningPolicyExt.canProvision(false, true))
        assertFalse(ProvisioningPolicyExt.canProvision(true, true))
    }
}
