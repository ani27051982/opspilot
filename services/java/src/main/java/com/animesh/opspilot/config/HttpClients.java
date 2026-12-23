// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import java.time.Duration;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.web.client.RestClient;

/** One client per kind of call, each with its own time limits: a client without them can wait for ever. */
@Configuration
public class HttpClients {
    @Bean
    RestClient readRestClient(RestClient.Builder builder, OpsPilotProperties settings,
            ObjectProvider<ClientRegistrationRepository> registrations) {
        return agentService(builder, settings.agents(), registrations, settings.agents().read().timeout());
    }

    @Bean
    RestClient reportRestClient(RestClient.Builder builder, OpsPilotProperties settings,
            ObjectProvider<ClientRegistrationRepository> registrations) {
        return agentService(builder, settings.agents(), registrations, settings.agents().report().timeout());
    }

    @Bean
    RestClient policyRestClient(RestClient.Builder builder, OpsPilotProperties settings) {
        return builder.baseUrl(settings.policy().baseUrl())
                .requestFactory(limited(settings.policy().call().timeout())).build();
    }

    @Bean
    RestClient simulateRestClient(RestClient.Builder builder, OpsPilotProperties settings) {
        return builder.baseUrl(settings.sandbox().baseUrl())
                .requestFactory(limited(settings.sandbox().simulate().timeout())).build();
    }

    @Bean
    RestClient commandRestClient(RestClient.Builder builder, OpsPilotProperties settings) {
        return builder.baseUrl(settings.sandbox().baseUrl())
                .requestFactory(limited(settings.sandbox().command().timeout())).build();
    }

    private static RestClient agentService(RestClient.Builder builder, OpsPilotProperties.Agents service,
            ObjectProvider<ClientRegistrationRepository> registrations, Duration timeout) {
        builder.baseUrl(service.baseUrl()).requestFactory(limited(timeout));
        if (!service.clientRegistration().isBlank()) {
            builder.requestInterceptor(
                    new ServiceIdentity(registrations.getObject(), service.clientRegistration(), timeout));
        }
        return builder.build();
    }

    static SimpleClientHttpRequestFactory limited(Duration timeout) {
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(timeout);
        factory.setReadTimeout(timeout);
        return factory;
    }
}
